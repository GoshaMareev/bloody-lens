import { useState, useRef, useEffect } from 'react'
import {
  ArrowUp,
  KeyRound,
  ArrowUpRight,
  BookOpen,
  Check,
  Copy,
  Clock3,
  FileText,
  MessageSquarePlus,
  MessagesSquare,
  Activity,
  Database,
  LoaderCircle,
  Square,
  Server,
  X,
} from 'lucide-react'
import { Select } from './views'
import { Source, num } from './charts'
import { request } from './api'
import './chat.css'

type Hit = { source: string; line: number; raw: string }
type Diagnostics = {
  path: string
  stamp: string
  before: string
  current: string
  rows: [string, string, string][]
  note: string
}
type Evidence = Hit & {
  name: string
  kind: 'doc' | 'log'
  stats?: string
  similarity?: number
  diagnostics?: Diagnostics | null
}
type Result = {
  answer: string
  refs: Evidence[]
  model: string
  elapsed_ms: number
  retrieval_ms: number
  insufficient: boolean
  generated: boolean
  cost?: number
}
type Turn = { question: string; response?: Result; error?: string; partial?: boolean }
async function streamAnswer(
  payload: object,
  signal: AbortSignal,
  preview: (r: Result) => void,
): Promise<Result> {
  const res = await fetch('/api/rag', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Lens': 'local', Accept: 'application/x-ndjson' },
    body: JSON.stringify(payload),
    signal,
  })
  if (!res.ok || !res.body) throw new Error('Сервис чата недоступен')
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader()
  let buffer = '',
    answer = '',
    refs: Evidence[] = []
  while (true) {
    const { value, done } = await reader.read()
    if (done) break
    buffer += value
    const lines = buffer.split('\n')
    buffer = lines.pop() || ''
    for (const line of lines) {
      const event = JSON.parse(line)
      if (event.error) throw new Error(event.error)
      if (event.result) return event.result
      if (event.sources) refs = event.sources
      if (event.token) answer += event.token
    }
    preview({
      answer,
      refs,
      model: '',
      elapsed_ms: 0,
      retrieval_ms: 0,

      insufficient: false,
      generated: false,
    })
  }
  throw new Error('Ответ прерван')
}

type Status = { ready: boolean; model: string }
const samples = [
  [Activity, 'Почему возникли ошибки 504?', 'Таймауты, P95 и признаки перегрузки'],
  [Clock3, 'Какие P95 и P99 у запросов?', 'Задержки за выбранный период'],
  [BookOpen, 'Что означает код 429?', 'Поиск в инструкциях и журнале'],
] as const
const incidentSamples = [
  samples[0],
  [Server, 'Что говорят метрики о причине 503?', 'Очередь шлюза, CPU и занятость пула'],
  [Clock3, 'Была ли перегрузка в 14:08 UTC?', 'Сравнение с предыдущими пятью минутами'],
] as const

function Measurements({ data }: { data: Diagnostics }) {
  return (
    <div className="incident">
      <div>{data.path} · {data.stamp} UTC · все статусы</div>
      <table>
        <thead>
          <tr>
            <th>Показатель</th>
            <th>{data.before}</th>
            <th>{data.current}</th>
          </tr>
        </thead>
        <tbody>
          {data.rows.map(([label, before, during]) => (
            <tr key={label}>
              <th scope="row">{label}</th>
              <td>{before}</td>
              <td>{during}</td>
            </tr>
          ))}
        </tbody>
      </table>
      {data.note && <div>{data.note}</div>}
    </div>
  )
}

function Reply({
  result: r,
  inspect,
  partial,
}: {
  partial?: boolean
  result: Result
  inspect: (h: Hit) => void
}) {
  const [copied, setCopy] = useState(false)
  const [problem, warn] = useState('')
  const open = async (ref: Evidence) => {
    try {
      const data = await request('/api/context?id=' + ref.source + '&line=' + ref.line)
      const row = data.lines.find(([line]: [number, string]) => line === ref.line)
      if (row) inspect({ ...ref, raw: row[1] })
    } catch {
      warn('Источник больше недоступен')
    }
  }
  return (
    <>
      <div className={partial ? 'draft answer' : 'answer'}>
        {r.answer.split(/(\[\d+\])/).map((s, i) => {
          const ref = r.refs[Number(s.slice(1, -1)) - 1]
          return i % 2 && ref ? (
            <button className="cite" key={i} onClick={() => open(ref)} title={ref.name}>
              {s}
            </button>
          ) : (
            s
          )
        })}
      </div>
      {r.refs.map(
        (ref, i) =>
          ref.stats && (
            <div key={i}>
              <div className="facts">
                <Activity />
                {ref.stats}
              </div>
              {ref.diagnostics && <Measurements data={ref.diagnostics} />}
            </div>
          ),
      )}
      {r.refs.length > 0 && (
        <div className="evidence">
          {r.refs.map((ref, i) => (
            <button key={i} onClick={() => open(ref)} title={ref.raw}>
              <span>[{i + 1}]</span>
              {ref.kind === 'doc' ? <FileText /> : <Server />}
              <b>{ref.name}</b>#{num(ref.line)}
              <ArrowUpRight />
            </button>
          ))}
        </div>
      )}
      {problem && <p className="red">{problem}</p>}
      {partial ? (
        <div className="thinking">
          <LoaderCircle className="spin" />
          Формулирую ответ…
        </div>
      ) : (
        <div className="timing">
          {r.generated ? r.model : 'Поиск по источникам'} · {num(r.elapsed_ms / 1000)} с{' '}
          {typeof r.cost === 'number' && ' · $' + r.cost.toFixed(6)}
          <button
            className="icon"
            title="Копировать ответ"
            onClick={async () => {
              await navigator.clipboard.writeText(r.answer)
              setCopy(true)
            }}
          >
            {copied ? <Check /> : <Copy />}
          </button>
        </div>
      )}
    </>
  )
}

function Connect({ status, onChange }: { status?: Status; onChange: (s: Status) => void }) {
  const [busy, wait] = useState(false)
  const [error, warn] = useState('')
  const secret = useRef<HTMLInputElement>(null)
  async function change(key: string) {
    wait(true)
    warn('')
    try {
      const result = await request('/api/rag/key', {
        method: 'POST',
        headers: { 'X-Lens': 'local', 'Content-Type': 'application/json' },
        body: JSON.stringify({ key }),
      })
      if (secret.current) secret.current.value = ''
      onChange(result)
    } catch (e) {
      warn((e as Error).message)
    } finally {
      wait(false)
    }
  }
  return (
    <div className="connection">
      {status?.ready ? (
        <button className="btn" disabled={busy} onClick={() => change('')}>
          <KeyRound />
          Отключить ключ
        </button>
      ) : (
        <form
          autoComplete="off"
          onSubmit={(e) => {
            e.preventDefault()
            if (secret.current?.value.trim()) change(secret.current.value)
          }}
        >
          <label className="field">
            <KeyRound />
            <input
              type="password"
              autoComplete="off"
              placeholder="Ключ OpenRouter"
              aria-label="Ключ OpenRouter"
              ref={secret}
              required
              maxLength={260}
            />
          </label>
          <button className="btn" type="submit" disabled={busy}>
            {busy ? 'Проверяю…' : 'Подключить'}
          </button>
          <small>
            <a href="https://openrouter.ai/settings/keys" target="_blank" rel="noreferrer">
              Создать ключ ↗
            </a>{' '}
            · Хранится в памяти до перезапуска Lens.
          </small>
        </form>
      )}
      {error && <p className="red">{error}</p>}
    </div>
  )
}
export function Chat({
  sources,
  active,
  minutes,
  inspect,
  initial,
}: {
  sources: Source[]
  active: string
  minutes: string
  inspect: (h: Hit) => void
  initial: string
}) {
  const [status, setStatus] = useState<Status>()
  const [review, show] = useState<{ question: string; prompt: string; model: string }>()
  const [value, type] = useState(initial)
  const [source, choose] = useState(active)
  const [period, setPeriod] = useState(minutes)
  const [busy, setBusy] = useState(false)
  const [turns, set] = useState<Turn[]>([])
  const box = useRef<HTMLTextAreaElement>(null)
  const list = useRef<HTMLDivElement>(null)
  const controller = useRef<AbortController | null>(null)
  const current = sources.find((s) => s.id === source)
  const showTime = current?.timed && !!current.valid
  useEffect(() => {
    let active = true
    async function check() {
      try {
        const s = await request('/api/rag/status')
        if (active) setStatus(s)
      } catch {
        if (active) setStatus({ ready: false, model: 'OpenRouter' })
      }
    }
    check()
    const id = setInterval(check, 15000)
    return () => {
      active = false
      clearInterval(id)
      controller.current?.abort()
    }
  }, [])
  useEffect(() => {
    if (list.current) list.current.scrollTop = list.current.scrollHeight
  }, [turns, busy])
  useEffect(() => {
    if (!busy && initial) box.current?.focus()
  }, [initial])
  function reset() {
    show(undefined)
    controller.current?.abort()
    controller.current = null
    setBusy(false)
    set([])
    type('')
  }
  async function send(raw: string, approved?: string) {
    const question = raw.trim()
    if (!question || busy) return
    const abort = new AbortController()
    controller.current = abort
    setBusy(true)
    type('')
    const previous = turns.filter((t) => t.response && !t.response.insufficient).at(-1)?.question || ''
    const history = turns.slice(-19)
    const args = { question, previous, source, minutes: showTime ? period : 0 }
    set([...history, { question }])
    try {
      if (!approved) {
        const preview = await request('/api/rag/preview', {
          method: 'POST',
          headers: { 'X-Lens': 'local', 'Content-Type': 'application/json' },
          body: JSON.stringify(args),
          signal: abort.signal,
        })
        if (abort.signal.aborted) return
        if (preview.prompt) {
          set(turns)
          type(question)
          show({ question, prompt: preview.prompt, model: preview.model })
        } else set([...history, { question, response: preview }])
        return
      }
      show(undefined)
      const response = await streamAnswer({ ...args, approved }, abort.signal, (r) => {
        if (!abort.signal.aborted) set([...history, { question, response: r, partial: true }])
      })
      if (!abort.signal.aborted) set([...history, { question, response }])
    } catch (e) {
      if (controller.current === abort)
        set([
          ...history,
          { question, error: abort.signal.aborted ? 'Ожидание остановлено' : (e as Error).message },
        ])
    } finally {
      if (controller.current === abort) {
        controller.current = null
        setBusy(false)
        requestAnimationFrame(() => box.current?.focus())
      }
    }
  }
  return (
    <section className="rag">
      <div className="raghead">
        <div>
          <h1>Bloody RAG</h1>
          <small className={status?.ready ? 'online' : ''}>
            <i />
            {!status
              ? 'Подключение…'
              : status.ready
                ? status.model + ' · OpenRouter'
                : 'OpenRouter · нужен ключ'}
          </small>
        </div>
        <button className="btn" onClick={reset}>
          <MessageSquarePlus />
          Новый чат
        </button>
      </div>
      <div className="scope">
        <Select
          value={source}
          icon={<Database />}
          label="Данные чата"
          set={(id) => {
            reset()
            choose(id)
          }}
        >
          {sources
            .filter((s) => s.valid)
            .map((s) => (
              <option key={s.id} value={s.id}>
                {s.name} + {s.demo ? 'демодокументы' : 'свои документы'}
              </option>
            ))}
          <option value="docs">Только документы</option>
          {sources
            .filter((s) => !s.valid)
            .map((s) => (
              <option key={s.id} value={s.id}>
                {s.name}
              </option>
            ))}
        </Select>
        {showTime && (
          <Select
            value={period}
            icon={<Clock3 />}
            label="Интервал чата"
            set={(v) => {
              reset()
              setPeriod(v)
            }}
          >
            <option value="15">Последние 15 минут</option>
            <option value="30">Последние 30 минут</option>
            <option value="60">Последний час</option>
            <option value="0">Весь период</option>
          </Select>
        )}
        {current?.demo && <small className="badge">Демо</small>}
      </div>
      {review && (
        <div className="shade center" onClick={() => show(undefined)}>
          <section
            className="card modal review"
            role="dialog"
            aria-label="Проверка запроса"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="panelhead">
              <h2>Что отправится в OpenRouter</h2>
              <button className="icon" aria-label="Закрыть" onClick={() => show(undefined)}>
                <X />
              </button>
            </div>
            <p>
              {review.model} · Запрос оплачивается с баланса OpenRouter. Проверьте текст на
              конфиденциальные данные.
            </p>
            <pre>{review.prompt}</pre>
            {!status?.ready && <Connect status={status} onChange={setStatus} />}
            <div className="actions">
              <button className="btn" onClick={() => show(undefined)}>
                Вернуться
              </button>
              <button
                className="btn primary"
                disabled={!status?.ready || busy}
                onClick={() => send(review.question, review.prompt)}
              >
                Отправить в OpenRouter
              </button>
            </div>
          </section>
        </div>
      )}
      <div className="thread" ref={list}>
        {!turns.length ? (
          <div className="starter">
            <div className="signal">
              <MessagesSquare />
            </div>
            <h2>{current?.valid ? 'Что разберём в логах?' : 'Что найти в документах?'}</h2>
            <p>
              {current?.valid
                ? 'Спросите об ошибках или задержках.'
                : 'Выберите документ или задайте вопрос по всей библиотеке.'}{' '}
              Откройте ссылки в ответе, чтобы проверить исходные строки.
            </p>
            <div className="starters">
              {(current?.valid
                ? current.demo && current.name === 'gateway-metrics.jsonl'
                  ? incidentSamples
                  : samples
                : current && !current.demo
                  ? []
                  : samples.filter((_, i) => i !== 1)
              ).map(([Icon, title, info]) => (
                <button
                  key={title}
                  onClick={() => {
                    type(title)
                    box.current?.focus()
                  }}
                >
                  <Icon />
                  <span>
                    {title}
                    <small>{info}</small>
                  </span>
                  <ArrowUpRight />
                </button>
              ))}
            </div>
          </div>
        ) : (
          turns.map((turn, i) => (
            <div key={i} className="turn">
              <div className="question">{turn.question}</div>
              <div className="response">
                <div className="bot">
                  <img src="/mark.svg" alt="" />
                  Bloody RAG
                </div>
                {turn.response ? (
                  <Reply partial={turn.partial} result={turn.response} inspect={inspect} />
                ) : turn.error ? (
                  <div className="red">
                    {turn.error}{' '}
                    <button className="btn" onClick={() => send(turn.question)}>
                      Повторить
                    </button>
                  </div>
                ) : (
                  <div className="thinking">
                    <LoaderCircle className="spin" />
                    Ищу по журналу и документам…
                  </div>
                )}
              </div>
            </div>
          ))
        )}
      </div>
      <div className="composer">
        {!review && <Connect status={status} onChange={setStatus} />}
        <div className="askbox">
          <textarea
            rows={2}
            ref={box}
            placeholder="Задайте вопрос по журналу или документам…"
            value={value}
            maxLength={600}
            onChange={(e) => type(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
                e.preventDefault()
                send(value)
              }
            }}
          />
          <div>
            <span>{value.length ? value.length + ' / 600' : 'Enter — проверить запрос'}</span>
            {value && (
              <button className="icon" aria-label="Очистить вопрос" onClick={() => type('')}>
                <X />
              </button>
            )}
            {busy ? (
              <button
                className="primary btn"
                aria-label="Остановить ожидание"
                onClick={() => controller.current?.abort()}
              >
                <Square />
              </button>
            ) : (
              <button
                className="primary btn"
                aria-label="Проверить запрос"
                disabled={!value.trim()}
                onClick={() => send(value)}
              >
                <ArrowUp />
              </button>
            )}
          </div>
        </div>
        <small>Поиск выполняется локально. Отправка в OpenRouter — после подтверждения.</small>
      </div>
    </section>
  )
}
