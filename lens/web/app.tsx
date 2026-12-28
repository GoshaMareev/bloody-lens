import { useEffect, useState } from 'react'
import { createRoot } from 'react-dom/client'
import {
  ScanSearch,
  LayoutDashboard,
  Radio,
  Activity,
  MessagesSquare,
  Logs,
  Route,
  Search,
  Database,
  PanelLeft,
  Upload,
  Download,
  Timer,
  CircleAlert,
  HardDrive,
  X,
  FileText,
  Trash2,
  ChevronRight,
  Clock3,
  FileUp,
  Command,
  SlidersHorizontal,
  Server,
  LoaderCircle,
} from 'lucide-react'
import '@fontsource-variable/manrope'
import './style.css'
import { Incidents } from './incidents'
import { Metrics } from './metrics'
import { Live } from './live'
import { Chat } from './chat'
import { Charts, type Filters, type Source, type Report, num, stamp } from './charts'
import { Events, Finder, Inspector, Routes, Select, State } from './views'
import { url, request, useData, post } from './api'

const pages = [
  ['overview', 'Обзор', LayoutDashboard, 'Обзор трафика'],
  ['live', 'Проекты', Radio, 'Проекты и поток логов'],
  ['metrics', 'Метрики', Activity, 'Метрики контейнеров'],
  ['incidents', 'Инциденты', ScanSearch, 'Расследование инцидентов'],
  ['logs', 'Журнал', Logs, 'Журнал запросов'],
  ['routes', 'Маршруты', Route, 'Маршруты'],
  ['search', 'Bloody Search', Search, 'Bloody Search'],
  ['rag', 'Bloody RAG', MessagesSquare, 'AI-чат'],
  ['sources', 'Источники', Database, 'Источники'],
] as const
const current = () => pages.find((p) => '#' + p[0] === location.hash) || pages[0]
const bytes = (size: number) =>
  size < 1024
    ? size + ' Б'
    : size < 1048576
      ? num(size / 1024) + ' КиБ'
      : num(size / 1048576) + ' МиБ'
function App() {
  const [sources, setSources] = useState<Source[]>([])
  const [err, fail] = useState('')
  const [selected, select] = useState(localStorage.getItem('lens-id') || '')
  const logs = sources.filter((s) => s.valid)
  const src = logs.find((s) => s.id === selected) || logs[0]
  const [[page, , , title], setPage] = useState(current)
  const [menu, toggle] = useState(false)
  const [collapsed, collapse] = useState(false)
  const [filters, filter] = useState<Filters>({})
  const [minutes, period] = useState(selected ? '0' : '60')
  const [target, scope] = useState('')
  const [phrase, setPhrase] = useState('')
  const [revision, resetPage] = useState(0)
  const [hit, inspect] = useState<{ source: string; line: number; raw: string }>()
  const [upload, dialog] = useState(false)
  const [kind, format] = useState('auto')
  const [busy, loading] = useState('')
  const [problem, warn] = useState('')
  const [drag, dragging] = useState(false)
  const analytics = !['search', 'sources', 'rag', 'live', 'metrics', 'incidents'].includes(page)
  const { data, error } = useData<Report>(
    src && ['overview', 'routes'].includes(page) ? url('overview', { id: src.id, minutes }) : '',
  )
  const reload = () =>
    request(url('sources'))
      .then(setSources)
      .catch((e) => fail(e.message))
  const go = (dest: string, f: Filters = {}, file = '', term = '') => {
    setPhrase(term)
    resetPage((n) => n + 1)
    filter(f)
    scope(file)
    toggle(false)
    inspect(undefined)
    location.hash = dest
    setPage(current())
    window.scrollTo(0, 0)
    if (dest === 'search')
      requestAnimationFrame(() => document.querySelector<HTMLInputElement>('#lookup')?.focus())
  }
  const journal = (f: Filters) => go('logs', f)
  const open = (item: Source) => {
    if (item.valid) {
      select(item.id)
      localStorage.setItem('lens-id', item.id)
      period(item.demo ? '60' : '0')
      go('overview')
    } else go('search', {}, item.id)
  }
  const showImport = () => {
    warn('')
    format('auto')
    dialog(true)
  }
  const send = async (files: File[], k: string) => {
    if (busy || !files.length) return
    dialog(true)
    warn('')
    let last: Source | undefined
    const errors: string[] = []
    for (const f of files) {
      loading(f.name)
      try {
        if (!f.size || f.size > 2 * 1024 ** 3) throw new Error('Нужен непустой файл до 2 ГиБ')
        last = await post(url('import', { name: f.name, kind: k }), f)
      } catch (e) {
        errors.push(f.name + ' — ' + (e as Error).message)
      }
    }
    await reload()
    loading('')
    if (errors.length) warn(errors.join('\n'))
    else if (last) {
      dialog(false)
      files.length === 1 ? open(last) : go('sources')
    }
  }
  const remove = async (s: Source) => {
    if (!confirm('Удалить «' + s.name + '» и его индекс из Docker?')) return
    try {
      await post(url('delete', { id: s.id }))
      if (s.id === selected) {
        localStorage.removeItem('lens-id')
        select('')
      }
      await reload()
    } catch (e) {
      alert((e as Error).message)
    }
  }
  useEffect(() => {
    reload()
  }, [])
  useEffect(() => {
    const route = () => {
      setPage(current())
      inspect(undefined)
      toggle(false)
    }
    const keys = (e: KeyboardEvent) => {
      if (e.key === 'Escape') {
        inspect(undefined)
        if (!busy) dialog(false)
        toggle(false)
        dragging(false)
      }
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k' && !upload) {
        e.preventDefault()
        go('search')
      }
    }
    window.addEventListener('hashchange', route)
    window.addEventListener('keydown', keys)
    return () => {
      window.removeEventListener('hashchange', route)
      window.removeEventListener('keydown', keys)
    }
  }, [busy, upload])
  useEffect(() => {
    document.title = page === 'search' ? 'Bloody Search' : title + ' · Bloody Lens v0.3'
  }, [page])
  if (!src) return <State error={err} />
  const time = (ms: number) =>
    new Date(ms).toLocaleDateString('ru', {
      day: 'numeric',
      month: 'short',
      year: 'numeric',
      timeZone: 'UTC',
    }) +
    ' ' +
    stamp(ms)
  const start =
    minutes === '0' ? src.start : Math.max(src.start, src.end + 1 - Number(minutes) * 60000)
  const range = src.timed
    ? time(start) +
      ' — ' +
      (Math.floor(start / 86400000) === Math.floor(src.end / 86400000)
        ? stamp(src.end)
        : time(src.end)) +
      ' UTC'
    : 'Строки 1–' + num(src.lines)
  return (
    <div
      className={'shell ' + (menu ? 'menu ' : '') + (collapsed ? 'collapsed' : '')}
      onDragOver={(e) => {
        e.preventDefault()
        if (!busy && e.dataTransfer.types.includes('Files')) dragging(true)
      }}
      onDrop={(e) => {
        e.preventDefault()
        dragging(false)
        send([...e.dataTransfer.files], upload ? kind : 'auto')
      }}
      onDragLeave={(e) => {
        if (!e.relatedTarget) dragging(false)
      }}
    >
      {menu && <div className="scrim" onClick={() => toggle(false)} />}
      <aside>
        <button className="brand" onClick={() => go('overview')}>
          <img src="/mark.svg" alt="" />
          Bloody Lens
        </button>
        <nav>
          <h4>Рабочая область</h4>
          {pages.map(([k, t, Icon]) => (
            <button className={page === k ? 'active' : ''} key={k} onClick={() => go(k)}>
              <Icon />
              {t}
              {k === 'sources' && <small>{sources.length}</small>}
            </button>
          ))}
          <hr />
          <h4>Быстрые фильтры</h4>
          <button onClick={() => journal({ code: '5' })}>
            <CircleAlert className="red" />
            Ошибки 5xx
          </button>
          <button onClick={() => journal({ slow: '1' })}>
            <Timer className="amber" />
            Медленные ≥ 1 с
          </button>
          <button onClick={() => journal({ code: '4' })}>
            <SlidersHorizontal className="blue" />
            Ошибки 4xx
          </button>
        </nav>
        <div className="local">
          <HardDrive />
          <div>
            Локальные данные
            <small>{bytes(sources.reduce((n, s) => n + s.size, 0))} · Docker · v0.3</small>
          </div>
          <i />
        </div>
      </aside>
      <main>
        <header>
          <button
            className="icon"
            aria-label="Меню"
            onClick={() => (window.innerWidth <= 900 ? toggle(!menu) : collapse(!collapsed))}
          >
            <PanelLeft />
          </button>
          <div className="divider" />
          {analytics ? (
            <>
              <Select
                icon={<Server />}
                value={src.id}
                label="Источник логов"
                set={(id) => open(logs.find((s) => s.id === id)!)}
              >
                {logs.map((s) => (
                  <option key={s.id} value={s.id}>
                    {s.name}
                  </option>
                ))}
              </Select>
              {src.demo && <small className="badge">Демо</small>}
            </>
          ) : (
            <b className="crumb">{title}</b>
          )}
          <span className="spacer" />
          <button className="shortcut" aria-label="Поиск" onClick={() => go('search')}>
            <Search />
            <span>Поиск</span>
            <kbd>
              <Command size={11} /> K
            </kbd>
          </button>
          <button className="primary btn" onClick={showImport} aria-label="Импорт">
            <Upload />
            <span>Импорт</span>
          </button>
        </header>
        <article>
          {page === 'rag' && (
            <Chat
              key={src.id + sources.length + phrase}
              sources={sources}
              active={src.id}
              minutes={minutes}
              inspect={inspect}
              initial={phrase}
            />
          )}
          {page !== 'rag' && (
            <div className="heading">
              <div>
                <h1>{title}</h1>
                {analytics && <p>{range}</p>}
              </div>
              {analytics && (
                <div className="actions">
                  {src.timed && (
                    <Select
                      label="Период"
                      icon={<Clock3 />}
                      value={minutes}
                      set={(m) => {
                        period(m)
                        filter({})
                      }}
                    >
                      <option value="15">Последние 15 минут</option>
                      <option value="30">Последние 30 минут</option>
                      <option value="60">Последний час</option>
                      <option value="0">Весь период</option>
                    </Select>
                  )}
                  <a
                    className="btn"
                    title="Скачать отчёт Blood за весь файл"
                    aria-label="Скачать отчёт"
                    download={src.name + '-report.json'}
                    href={url('report', { id: src.id })}
                  >
                    <Download />
                  </a>
                </div>
              )}
            </div>
          )}
          {page === 'incidents' && <Incidents />}
          {page === 'metrics' && <Metrics />}
          {page === 'live' && (
            <Live
              open={async (item) => {
                await reload()
                open(item)
              }}
            />
          )}
          {analytics && src.valid < src.lines && (
            <p className="warning">
              В аналитике пропущено строк — {num(src.lines - src.valid)}. Они доступны в Bloody
              Search.
            </p>
          )}
          {page === 'overview' &&
            (data ? (
              <Charts report={data} timed={src.timed} logs={journal} />
            ) : (
              <State error={error} />
            ))}
          {(page === 'overview' || page === 'logs') && (
            <Events
              source={src}
              minutes={minutes}
              key={page + src.id + '-' + minutes + '-' + revision}
              inspect={inspect}
              filters={page === 'overview' ? {} : filters}
              logs={page === 'overview' ? journal : filter}
              brief={page === 'overview'}
            />
          )}
          {page === 'routes' &&
            (data ? <Routes report={data} logs={journal} /> : <State error={error} />)}
          {page === 'search' && (
            <Finder
              key={target + '-' + sources.length + '-' + phrase}
              term={phrase}
              sources={sources}
              initial={target}
              inspect={inspect}
            />
          )}
          {page === 'sources' && (
            <>
              <button className="drop" onClick={showImport}>
                <FileUp />
                Перетащите файлы сюда или выберите их на компьютере
              </button>
              <section className="card library">
                {sources.map((s) => (
                  <div key={s.id}>
                    <button onClick={() => open(s)}>
                      {s.valid ? <Server /> : <FileText />}
                      <span>
                        {s.name} {s.demo && <small className="badge">Демо</small>}
                        <small>
                          {s.kind.toUpperCase()} · {num(s.lines)} стр. · {bytes(s.size)}
                        </small>
                      </span>
                      <ChevronRight />
                    </button>
                    {!s.demo && (
                      <button
                        className="icon"
                        aria-label={'Удалить ' + s.name}
                        onClick={() => remove(s)}
                      >
                        <Trash2 />
                      </button>
                    )}
                  </div>
                ))}
              </section>
            </>
          )}
        </article>
      </main>
      {hit && (
        <Inspector
          ask={(q) => {
            const origin = sources.find((s) => s.id === hit.source)
            if (origin?.valid) {
              select(origin.id)
              period('0')
            }
            go('rag', {}, '', q)
          }}
          find={(q) => go('search', {}, '', q)}
          hit={hit}
          close={() => inspect(undefined)}
          sources={sources}
          inspect={inspect}
        />
      )}
      {upload && (
        <div className="shade center" onClick={() => !busy && dialog(false)}>
          <section
            role="dialog"
            aria-label="Импорт файлов"
            className="card modal"
            onClick={(e) => e.stopPropagation()}
          >
            <div className="panelhead">
              <h2>Импорт файлов</h2>
              <button
                className="icon"
                disabled={!!busy}
                aria-label="Закрыть"
                onClick={() => dialog(false)}
              >
                <X />
              </button>
            </div>
            <p>Файлы UTF-8 до 2 ГиБ сохраняются в локальном томе Docker.</p>
            {busy ? (
              <div className="state">
                <LoaderCircle className="spin" />
                Индексация · {busy}
              </div>
            ) : (
              <>
                <Select label="Формат" value={kind} set={format}>
                  <option value="auto">Определить формат</option>
                  <option value="jsonl">JSONL</option>
                  <option value="nginx">Nginx + request_time</option>
                  <option value="text">Документ</option>
                </Select>
                <label className="drop">
                  <FileUp />
                  Выберите файлы или перетащите их сюда
                  <input
                    type="file"
                    multiple
                    onChange={(e) => {
                      send([...(e.target.files || [])], kind)
                      e.target.value = ''
                    }}
                  />
                </label>
                <p>
                  Для аналитики подходят JSONL с полями ip, path, status, ms и Nginx с длительностью
                  запроса. Текстовые документы доступны в поиске.
                </p>
                {problem && <p className="red">{problem}</p>}
              </>
            )}
          </section>
        </div>
      )}
      {drag && (
        <div className="shade center dragging">
          <div className="card">
            <Upload />
            Отпустите файлы для импорта
          </div>
        </div>
      )}
    </div>
  )
}
createRoot(document.getElementById('root')!).render(<App />)
