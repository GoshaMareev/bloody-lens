import { useEffect, useState, ReactNode } from 'react'
import {
  ArrowRight,
  MessagesSquare,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  CircleX,
  Clock3,
  Copy,
  FileText,
  ListFilter,
  LoaderCircle,
  Search,
  Star,
  X,
  Check,
  Regex,
  ArrowUpRight,
} from 'lucide-react'
import { type Source, type Report, type Filters, num, stamp } from './charts'
import { useData, url } from './api'

type Hit = { source: string; raw: string; line: number }
type Event = Omit<Hit, 'source'> & {
  method: string
  path: string
  ip: string
  status: number
  ts: number | null
  ms: number
}
type Inspect = (hit: Hit) => void
export function Select({
  value,
  label,
  set,
  children,
  icon,
}: {
  value: string
  label: string
  set: (v: string) => void
  children: ReactNode
  icon?: ReactNode
}) {
  return (
    <label className="select">
      {icon}
      <select aria-label={label} value={value} onChange={(e) => set(e.target.value)}>
        {children}
      </select>
      <ChevronDown size={13} />
    </label>
  )
}
export function State({ error, empty }: { error?: string; empty?: string }) {
  return (
    <div className={'state ' + (error ? 'red' : '')}>
      {error ? <CircleX /> : empty ? <Search /> : <LoaderCircle className="spin" />}
      {error || empty || 'Загрузка…'}
    </div>
  )
}
function Pager({ count, offset, set }: { count: number; offset: number; set: (n: number) => void }) {
  return count > 40 ? (
    <div className="pager">
      {num(offset + 1)}–{num(Math.min(offset + 40, count))} из {num(count)}
      <button className="icon" aria-label="Назад" disabled={!offset} onClick={() => set(offset - 40)}>
        <ChevronLeft />
      </button>
      <button
        className="icon"
        aria-label="Вперёд"
        disabled={offset + 40 >= count}
        onClick={() => set(offset + 40)}
      >
        <ChevronRight />
      </button>
    </div>
  ) : null
}
export function Events({
  source,
  minutes,
  inspect,
  filters: f,
  logs,
  brief = false,
}: {
  source: Source
  minutes: string
  inspect: Inspect
  filters: Filters
  logs: (filters: Filters) => void
  brief?: boolean
}) {
  const [offset, page] = useState(0)
  const change = (patch: Filters) => {
    page(0)
    logs({ ...f, ...patch })
  }
  const { data, error } = useData<{ rows: Event[]; count: number }>(
    url('events', { id: source.id, minutes, ...f, offset }),
    f.q ? 200 : 0,
  )
  const interval = (v: string) => (source.timed ? stamp(+v, true) : '#' + num(+v))
  return (
    <>
      {!brief && (
        <div className="filters">
          <label className="field">
            <Search />
            <input
              placeholder="Фильтр по содержимому строки"
              value={f.q || ''}
              onChange={(e) => change({ q: e.target.value })}
            />
          </label>
          <Select
            label="HTTP-статус"
            icon={<ListFilter />}
            value={f.code || ''}
            set={(code) => change({ code })}
          >
            <option value="">Все статусы</option>
            <option value="errors">Ошибки</option>
            {[1, 2, 3, 4, 5].map((c) => (
              <option key={c} value={c}>
                {c}xx
              </option>
            ))}
          </Select>
          <Select label="Метод" value={f.method || ''} set={(method) => change({ method })}>
            <option value="">Все методы</option>
            {['GET', 'POST', 'PUT', 'PATCH', 'DELETE', 'HEAD', 'OPTIONS'].map((m) => (
              <option key={m}>{m}</option>
            ))}
          </Select>
          <Select label="Сортировка" value={f.sort || ''} set={(sort) => change({ sort })}>
            <option value="">Сначала новые</option>
            <option value="slow">Сначала медленные</option>
          </Select>
          <button
            className={'btn ' + (f.slow ? 'selected' : '')}
            onClick={() => change({ slow: f.slow ? '' : '1' })}
          >
            <Clock3 />≥ 1 с
          </button>
          {f.lo && (
            <button className="btn selected" onClick={() => change({ lo: '', hi: '' })}>
              {interval(f.lo)} – {interval(f.hi)}
              <X />
            </button>
          )}
          {f.path && (
            <button className="btn selected" onClick={() => change({ path: '' })}>
              {f.path}
              <X />
            </button>
          )}
          {Object.values(f).some(Boolean) && (
            <button
              className="flat"
              onClick={() => {
                page(0)
                logs({})
              }}
            >
              Сбросить
            </button>
          )}
        </div>
      )}
      <section className="card">
        <div className="panelhead">
          <h2>
            {brief ? 'Последние запросы' : 'Запросы'}
            {!brief && data && <small> · {num(data.count)}</small>}
          </h2>
          {brief && (
            <button className="flat" onClick={() => logs({})}>
              Весь журнал <ArrowRight size={14} />
            </button>
          )}
        </div>
        {!data ? (
          <State error={error} />
        ) : data.count === 0 ? (
          <State empty="По этим фильтрам запросов нет" />
        ) : (
          <>
            <div className="scroll">
              <table>
                <thead>
                  <tr>
                    <th>{source.timed ? 'Время · UTC' : 'Строка'}</th>
                    <th>Метод</th>
                    <th>Маршрут</th>
                    <th>Статус</th>
                    <th>Задержка</th>
                    <th>IP-адрес</th>
                    <th />
                  </tr>
                </thead>
                <tbody>
                  {data.rows.slice(0, brief ? 8 : 40).map((e) => (
                    <tr
                      key={e.line}
                      tabIndex={0}
                      onKeyDown={(ev) => {
                        if (ev.key === 'Enter') inspect({ ...e, source: source.id })
                      }}
                      onClick={() => inspect({ ...e, source: source.id })}
                    >
                      <td>{source.timed && e.ts !== null ? stamp(e.ts, true) : '#' + num(e.line)}</td>
                      <td>
                        <b
                          className={
                            'method ' +
                            (['GET', 'POST', 'PUT', 'PATCH', 'DELETE'].includes(e.method)
                              ? e.method
                              : '')
                          }
                        >
                          {e.method}
                        </b>
                      </td>
                      <td className="path">{e.path}</td>
                      <td>
                        <b className={'status s' + Math.floor(e.status / 100)}>{e.status}</b>
                      </td>
                      <td className={e.ms >= 1000 ? 'amber' : ''}>{num(e.ms)} мс</td>
                      <td>{e.ip}</td>
                      <td>
                        <ChevronRight size={14} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            {!brief && (
              <Pager
                count={data.count}
                offset={offset}
                set={(n) => {
                  page(n)
                  window.scrollTo(0, 0)
                }}
              />
            )}
          </>
        )}
      </section>
    </>
  )
}

export function Routes({ report, logs }: { report: Report; logs: (f: Filters) => void }) {
  const [sort, set] = useState<'count' | 'avg' | 'max' | 'errors'>('count')
  const [q, filter] = useState('')
  const items = report.routes.filter((r) => r.path.includes(q)).sort((a, b) => b[sort] - a[sort])
  return (
    <>
      <div className="filters">
        <label className="field">
          <Search />
          <input placeholder="Найти маршрут" value={q} onChange={(e) => filter(e.target.value)} />
        </label>
        <Select label="Сортировка" value={sort} set={(s) => set(s as typeof sort)}>
          <option value="count">По запросам</option>
          <option value="avg">По средней задержке</option>
          <option value="max">По максимальной задержке</option>
          <option value="errors">По ошибкам</option>
        </Select>
      </div>
      <section className="card">
        <div className="panelhead">
          <h2>Популярные маршруты</h2>
          <small>Топ {num(report.routes.length)}</small>
        </div>
        <div className="scroll">
          <table>
            <thead>
              <tr>
                <th>Маршрут</th>
                <th>Запросы</th>
                <th>Ошибки</th>
                <th>Средняя</th>
                <th>Максимум</th>
                <th />
              </tr>
            </thead>
            <tbody>
              {items.map((r) => (
                <tr
                  tabIndex={0}
                  key={r.path}
                  onKeyDown={(e) => {
                    if (e.key === 'Enter') logs({ path: r.path })
                  }}
                  onClick={() => logs({ path: r.path })}
                >
                  <td className="path">{r.path}</td>
                  <td>
                    {num(r.count)}
                    <div
                      className="bar"
                      style={{ width: (100 * r.count) / report.routes[0].count + '%' }}
                    />
                  </td>
                  <td className={r.errors ? 'red' : ''}>
                    {num(r.errors)} · {num((100 * r.errors) / r.count)}%
                  </td>
                  <td>{num(r.avg)} мс</td>
                  <td>{num(r.max)} мс</td>
                  <td>
                    <ArrowUpRight size={15} />
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!items.length && <State empty="Маршрут не найден" />}
      </section>
    </>
  )
}

function excerpt(raw: string, q: string) {
  const tokens = q.match(/[\p{L}\p{N}]+/gu) || []
  if (!tokens.length) return raw.slice(0, 600)
  const pattern = new RegExp('(' + tokens.join('|') + ')', 'iu')
  const start = Math.max(0, raw.search(pattern) - 120)
  return (
    <>
      {start > 0 ? '…' : ''}
      {raw
        .slice(start, start + 600)
        .split(pattern)
        .map((s, i) => (i % 2 ? <mark key={i}>{s}</mark> : s))}
      {raw.length > start + 600 ? '…' : ''}
    </>
  )
}
export function Finder({
  sources,
  inspect,
  initial,
  term,
}: {
  term: string
  sources: Source[]
  inspect: Inspect
  initial: string
}) {
  const [source, choose] = useState(initial)
  const [kind, type] = useState('')
  const [query, input] = useState(term)
  const [mode, switchMode] = useState('text')
  const [offset, page] = useState(0)
  const [saved, save] = useState<{ q: string; mode: string }[]>(() =>
    JSON.parse(localStorage.getItem('lens-pins') || '[]'),
  )
  const q = query.trim()
  const pinned = saved.some((p) => p.q === q && p.mode === mode)
  const { data, error } = useData<{
    rows: Hit[]
    count: number
    counts: Record<string, number>
    elapsed: number
  }>(q ? url('search', { q, mode, source, kind, offset }) : '', mode === 'regex' ? 450 : 230)
  const toggle = () => {
    const pins = pinned ? saved.filter((p) => p.q !== q || p.mode !== mode) : [{ q, mode }, ...saved]
    save(pins)
    localStorage.setItem('lens-pins', JSON.stringify(pins))
  }
  const lookup = (term: string, m = 'text') => {
    input(term)
    switchMode(m)
    page(0)
  }
  return (
    <>
      <label className="field big">
        <Search />
        <input
          autoFocus
          id="lookup"
          type="search"
          value={query}
          maxLength={256}
          placeholder={mode === 'text' ? 'Найти в логах и документах…' : 'Регулярное выражение Blood…'}
          onChange={(e) => lookup(e.target.value, mode)}
        />
        <button
          type="button"
          title="Regex"
          aria-pressed={mode === 'regex'}
          className={'icon ' + (mode === 'regex' ? 'selected' : '')}
          onClick={() => lookup(query, mode === 'text' ? 'regex' : 'text')}
        >
          <Regex />
        </button>
        <button
          type="button"
          title={pinned ? 'Открепить' : 'Сохранить запрос'}
          disabled={!q}
          className="icon"
          onClick={toggle}
        >
          <Star fill={pinned ? 'currentColor' : 'none'} />
        </button>
      </label>
      <div className="filters tabs">
        {[
          ['', 'Всё'],
          ['logs', 'Логи'],
          ['text', 'Документы'],
        ].map(([k, t]) => (
          <button
            key={k}
            className={'flat ' + (k === kind ? 'selected' : '')}
            onClick={() => {
              type(k)
              choose('')
              page(0)
            }}
          >
            {t}
          </button>
        ))}
        <Select
          label="Область поиска"
          value={source}
          set={(v) => {
            choose(v)
            page(0)
          }}
        >
          <option value="">Все файлы</option>
          {sources
            .filter((s) => !kind || !!s.valid === (kind === 'logs'))
            .map((s) => (
              <option value={s.id} key={s.id}>
                {s.name}
              </option>
            ))}
        </Select>
      </div>
      {saved.length > 0 && (
        <div className="pins">
          {saved.map((p) => (
            <button className="btn" key={p.mode + p.q} onClick={() => lookup(p.q, p.mode)}>
              <Star />
              {p.q}
            </button>
          ))}
        </div>
      )}
      {!q ? (
        <section className="card suggestions">
          <h2>{mode === 'regex' ? 'Регулярные выражения' : 'Примеры поиска'}</h2>
          <p>
            {mode === 'regex'
              ? 'Blood проверяет каждую строку с учётом регистра.'
              : 'Введите начало слова или несколько слов. Для точной фразы используйте кавычки.'}
          </p>
          {(mode === 'regex'
            ? ['50[024]', 'timeout|expired', '(?i)post']
            : ['"upstream timeout"', '504 checkout', 'платёж', 'rate limit']
          ).map((t) => (
            <button key={t} onClick={() => lookup(t, mode)}>
              <Search />
              {t}
              <ArrowUpRight />
            </button>
          ))}
        </section>
      ) : !data ? (
        <State error={error} />
      ) : !data.count ? (
        <State empty="Совпадений нет. Попробуйте другой запрос." />
      ) : (
        <section className="card results">
          <div className="panelhead">
            <h2>Совпадения · {num(data.count)}</h2>
            <small>
              Файлов {Object.keys(data.counts).length} · {num(data.elapsed)} мс
            </small>
          </div>
          {data.rows.map((h) => (
            <button key={h.source + h.line} onClick={() => inspect(h)}>
              <span>
                <FileText />
                {sources.find((s) => s.id === h.source)?.name}
                <small>#{h.line}</small>
              </span>
              <code>{excerpt(h.raw, mode === 'text' ? q : '')}</code>
            </button>
          ))}
          <Pager
            count={data.count}
            offset={offset}
            set={(n) => {
              page(n)
              window.scrollTo(0, 0)
            }}
          />
        </section>
      )}
    </>
  )
}
export function Inspector({
  hit,
  sources,
  close,
  inspect,
  find,
  ask,
}: {
  ask: (q: string) => void
  find: (q: string) => void
  hit: Hit
  sources: Source[]
  close: () => void
  inspect: Inspect
}) {
  const { source: id, raw, line } = hit
  const { data, error } = useData<{ lines: [number, string][] }>(url('context', { id, line }))
  const [copied, copy] = useState('')
  useEffect(() => copy(''), [id, line])
  let pretty = raw
  let query = ''
  let prompt = ''
  try {
    const obj = JSON.parse(raw)
    pretty = JSON.stringify(obj, null, 2)
    if (obj?.status && obj?.path)
      prompt = ('Что означает HTTP ' + obj.status + ' на ' + obj.path + '?').slice(0, 600)
    const value = obj?.message || obj?.path
    if (typeof value === 'string') query = value.split(' · ')[0].slice(0, 240)
  } catch {}
  return (
    <div className="shade" onClick={close}>
      <section
        className="drawer"
        role="dialog"
        aria-label="Событие"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="panelhead">
          <h2>Строка #{num(line)}</h2>
          <button className="icon" aria-label="Закрыть" onClick={close}>
            <X />
          </button>
        </div>
        <p>{sources.find((s) => s.id === id)?.name}</p>
        <pre>{pretty}</pre>
        <div className="filters">
          <button
            className="btn"
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(raw)
                copy('Скопировано')
              } catch {
                copy('Выделите текст вручную')
              }
            }}
          >
            {copied ? <Check /> : <Copy />}
            {copied || 'Копировать оригинал'}
          </button>
          {prompt && (
            <button className="btn" onClick={() => ask(prompt)}>
              <MessagesSquare />
              Спросить AI
            </button>
          )}
          {query && (
            <button className="btn" onClick={() => find(query)}>
              <Search />
              Найти похожие
            </button>
          )}
        </div>
        <h3>Контекст</h3>
        {!data ? (
          <State error={error} />
        ) : (
          data.lines.map(([n, s]) => (
            <button
              className={'context ' + (n === line ? 'selected' : '')}
              key={n}
              onClick={() => inspect({ source: id, line: n, raw: s })}
            >
              <small>{n}</small>
              <code>{s.slice(0, 600)}</code>
            </button>
          ))
        )}
      </section>
    </div>
  )
}
