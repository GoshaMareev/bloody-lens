import { useEffect, useState } from 'react'
import {
  Boxes,
  Cable,
  Check,
  Clock3,
  Copy,
  FolderPlus,
  Pause,
  Play,
  Search,
  Camera,
  X,
} from 'lucide-react'
import { Select } from './views'
import { request, post, url } from './api'
import { num, type Source } from './charts'
import './live.css'

type Project = { id: string; name: string }
type Sample = { bucket: number; n: number; errors: number; warnings: number }
type Row = { at: string; level: string; source: string; raw: string }
type Feed = { now: number; series: Sample[]; rows: Row[]; dropped: number }
const time = (seconds: number) => new Date(seconds * 1000).toISOString().slice(11, 16)
function Volume({ feed, step }: { feed: Feed; step: number }) {
  const end = Math.floor(feed.now / step)
  const groups = new Map(feed.series.map((s) => [s.bucket, s]))
  const points = Array.from({ length: 61 }, (_, i) => groups.get(end - 60 + i))
  const peak = Math.max(1, ...feed.series.map((s) => s.n))
  const count = (field: 'n' | 'errors' | 'warnings') =>
    feed.series.reduce((total, p) => total + p[field], 0)
  return (
    <div className="card volume">
      <div className="stream-line">
        <strong>
          События <b>{num(count('n'))}</b>
        </strong>
        <span className="push">
          Ошибки <b className="red">{num(count('errors'))}</b>
        </span>
        <span>
          Предупреждения <b className="amber">{num(count('warnings'))}</b>
        </span>
      </div>
      <div className="histogram" role="img" aria-label={'Событий за период ' + count('n')}>
        {points.map((p, i) => (
          <div key={i} title={time((end - 60 + i) * step) + ' UTC · ' + (p?.n || 0)}>
            {p && (
              <>
                <i style={{ height: ((p.n - p.errors - p.warnings) / peak) * 100 + '%' }} />
                <i style={{ height: (p.warnings / peak) * 100 + '%', background: '#f9bf64' }} />
                <i style={{ height: (p.errors / peak) * 100 + '%', background: 'var(--red)' }} />
              </>
            )}
          </div>
        ))}
      </div>
      <div className="stream-axis" aria-label="Время UTC">
        {[60, 45, 30, 15, 0].map((n) => (
          <span key={n}>{time(feed.now - n * step)}</span>
        ))}
      </div>
    </div>
  )
}

function describe(raw: string) {
  try {
    const data = JSON.parse(raw)
    if (data && typeof data === 'object') {
      if (data.path && data.status)
        return [
          data.status,
          data.method,
          data.path,
          Number.isFinite(data.ms) ? data.ms + ' мс' : '',
          data.message,
        ]
          .filter(Boolean)
          .join('  ')
      if (typeof data.message === 'string') return data.message
    }
  } catch {}
  return raw
}

export function Live({ open }: { open: (item: Source) => Promise<void> }) {
  const [projects, setProjects] = useState<Project[]>([])
  const [project, setProject] = useState('')
  const [feed, update] = useState<Feed>()
  const [pause, freeze] = useState(false)
  const [level, filter] = useState('')
  const [q, type] = useState('')
  const [minutes, period] = useState('15')
  const [panel, show] = useState('')
  const [name, label] = useState('')
  const [id, identify] = useState('')
  const [container, setContainer] = useState('')
  const [error, fail] = useState('')
  const [offline, connection] = useState('')
  const [busy, wait] = useState(false)
  const [copied, copy] = useState(false)
  const params = { project, minutes, level, q }
  const route = url('live', params)
  const choose = (key: string) => {
    localStorage.setItem('lens-project', key)
    setProject(key)
    freeze(false)
    type('')
    filter('')
    show('')
    fail('')
    copy(false)
  }
  useEffect(() => {
    request('/api/projects')
      .then((rows: Project[]) => {
        setProjects(rows)
        choose(rows.find((x) => x.id === localStorage.getItem('lens-project'))?.id || rows[0].id)
      })
      .catch((e) => fail(e.message))
  }, [])
  useEffect(() => {
    update(undefined)
    freeze(false)
  }, [route])
  useEffect(() => {
    if (!project || pause) return
    let active = true
    let timer: number
    async function poll() {
      try {
        const data = await request(route)
        if (active) {
          update(data)
          connection('')
        }
      } catch (e) {
        if (active) connection((e as Error).message)
      }
      if (active) timer = window.setTimeout(poll, 3000)
    }
    timer = window.setTimeout(poll, 180)
    return () => {
      active = false
      window.clearTimeout(timer)
    }
  }, [route, pause, project])
  async function run(action: () => Promise<void>) {
    wait(true)
    fail('')
    try {
      await action()
    } catch (e) {
      fail((e as Error).message)
    } finally {
      wait(false)
    }
  }
  async function create() {
    const item = await request('/api/projects', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Lens': 'local' },
      body: JSON.stringify({ name, id }),
    })
    setProjects([...projects, item])
    choose(item.id)
    label('')
    identify('')
    show('docker')
  }
  const valid = /^[a-zA-Z0-9][a-zA-Z0-9_.-]{0,99}$/.test(container)
  const cmd = './bin/connect ' + project + ' ' + (valid ? container : 'CONTAINER')
  return (
    <section className="live">
      <div className="stream-line stream-top">
        <Select value={project} label="Проект" icon={<Boxes />} set={choose}>
          {projects.map((p) => (
            <option key={p.id} value={p.id}>
              {p.name}
            </option>
          ))}
        </Select>
        <button className="btn" onClick={() => show(panel === 'new' ? '' : 'new')}>
          <FolderPlus />
          Новый проект
        </button>
        <button className="btn push" onClick={() => show(panel === 'docker' ? '' : 'docker')}>
          <Cable />
          Подключить Docker
        </button>
        <button
          className="btn primary"
          title="Последние 1000 событий по текущему фильтру"
          disabled={busy || !feed?.rows.length || pause}
          onClick={() => run(async () => open(await post(url('live/snapshot', params))))}
        >
          <Camera />
          Сохранить срез
        </button>
      </div>
      {panel && (
        <div className="card connector">
          <button
            aria-label="Закрыть панель"
            className="icon"
            onClick={() => {
              show('')
              fail('')
            }}
          >
            <X />
          </button>
          {panel === 'new' ? (
            <form
              onSubmit={(e) => {
                e.preventDefault()
                run(create)
              }}
            >
              <h3>Новый проект</h3>
              <div className="stream-line">
                <input
                  autoFocus
                  className="field"
                  placeholder="Название проекта"
                  aria-label="Название проекта"
                  required
                  maxLength={60}
                  value={name}
                  onChange={(e) => label(e.target.value)}
                />
                <input
                  className="field"
                  placeholder="my-service"
                  aria-label="Идентификатор"
                  required
                  maxLength={40}
                  pattern="[a-z][a-z0-9\-]{1,39}"
                  value={id}
                  onChange={(e) => identify(e.target.value)}
                />
                <button className="primary btn" disabled={busy}>
                  Создать
                </button>
              </div>
              <p>
                Идентификатор нужен для подключения контейнера. Используйте латинские буквы в нижнем
                регистре, цифры и дефисы.
              </p>
            </form>
          ) : (
            <>
              <h3>Логи контейнера</h3>
              <p>
                Укажите имя из docker ps и запустите команду в каталоге репозитория. В проект
                попадут новые строки stdout и stderr. Для остановки нажмите Ctrl+C.
              </p>
              <div className="stream-line">
                <input
                  className="field"
                  aria-label="Имя контейнера"
                  placeholder="Имя контейнера"
                  value={container}
                  onChange={(e) => {
                    setContainer(e.target.value)
                    copy(false)
                  }}
                />
                <code>{cmd}</code>
                <button
                  className="btn"
                  disabled={!valid}
                  onClick={() =>
                    run(async () => {
                      await navigator.clipboard.writeText(cmd)
                      copy(true)
                    })
                  }
                >
                  {copied ? <Check /> : <Copy />}
                  {copied ? 'Скопировано' : 'Копировать'}
                </button>
              </div>
            </>
          )}
        </div>
      )}
      {(error || offline) && (
        <p role="alert" className="red">
          {error || offline}
        </p>
      )}
      {!!feed?.dropped && (
        <p className="amber">Пропущено локальных событий Lens — {feed.dropped}</p>
      )}
      <div className="stream-line controls">
        <label className="field">
          <Search />
          <input
            aria-label="Поиск в потоке"
            placeholder="Найти в потоке…"
            maxLength={150}
            value={q}
            onChange={(e) => type(e.target.value)}
          />
        </label>
        <Select value={level} label="Уровень" set={filter}>
          <option value="">Все уровни</option>
          <option value="info">Info</option>
          <option value="warn">Warn</option>
          <option value="error">Error</option>
        </Select>
        <Select value={minutes} label="Интервал потока" icon={<Clock3 />} set={period}>
          <option value="15">15 минут</option>
          <option value="60">1 час</option>
          <option value="1440">24 часа</option>
        </Select>
        <button className="btn" disabled={!feed} onClick={() => freeze(!pause)}>
          {pause ? <Play /> : <Pause />}
          {pause ? 'Продолжить' : 'Пауза'}
        </button>
      </div>
      {feed && (
        <>
          <Volume feed={feed} step={Number(minutes)} />
          <section className="card tail">
            <div className="stream-line">
              <h3>Поток логов</h3>
              <span className={'push ' + (!pause && !offline ? 'fresh' : '')}>
                {offline ? 'Нет связи' : pause ? 'На паузе' : 'Обновление каждые 3 с'}
              </span>
            </div>
            <div className="log-line labels">
              <span title="Время приёма события в ClickHouse">Время UTC</span>
              <span>Уровень</span>
              <span>Источник</span>
              <span>Событие</span>
            </div>
            {feed.rows.map((r, i) => (
              <details key={r.at + r.source + r.raw.slice(0, 32) + i}>
                <summary className="log-line">
                  <time title={r.at}>{r.at.slice(11)}</time>
                  <b className={r.level}>{r.level}</b>
                  <span>{r.source}</span>
                  <code>{describe(r.raw)}</code>
                </summary>
                <pre>{r.raw}</pre>
              </details>
            ))}
            {!feed.rows.length && (
              <p>
                {q || level
                  ? 'Нет событий по этим фильтрам.'
                  : 'Пока нет событий. Подключите контейнер или выберите другой интервал.'}
              </p>
            )}
            <footer>До 100 последних строк · Хранение 7 дней · ClickHouse</footer>
          </section>
        </>
      )}
    </section>
  )
}
