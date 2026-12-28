import { useState } from 'react'
import { Activity, CircleAlert, Timer, Globe2, ArrowUpRight } from 'lucide-react'

export type Source = {
  id: string
  name: string
  kind: string
  valid: number
  lines: number
  demo: boolean
  size: number
  timed: boolean
  start: number
  end: number
}
export type Filters = Record<string, string>
type Metrics = { n: number; errors: number; ips: number; p95: number }
type Bucket = Metrics & { lo: number; hi: number }
export type Report = {
  stats: Metrics
  series: Bucket[]
  codes: Record<string, number>
  routes: { path: string; count: number; avg: number; max: number; errors: number }[]
  lo: number
  hi: number
}
export const num = (v: number) => v.toLocaleString('ru-RU', { maximumFractionDigits: 1 })
export const stamp = (t: number, seconds = false) =>
  new Date(t).toISOString().slice(11, seconds ? 23 : 16)
const colors = ['#a6aab6', '#a6aab6', '#57d7b4', '#729fff', '#f4bd67', '#ff717a']
const metrics = [
  ['n', 'Всего запросов', Activity, '#5cdec3'],
  ['errors', 'Ошибки 4xx и 5xx', CircleAlert, '#ff737d'],
  ['p95', 'Задержка P95', Timer, '#f9bb6a'],
  ['ips', 'Уникальные IP', Globe2, '#83aaff'],
] as const

function Curve({
  values,
  max,
  color,
  id,
  mini = false,
}: {
  values: number[]
  max: number
  color: string
  id: string
  mini?: boolean
}) {
  const a = values.length === 1 ? [...values, ...values] : values
  const step = 1000 / (a.length - 1)
  const y = a.map((v) => 100 - (99 * v) / max)
  const d = y.reduce(
    (path, v, i) =>
      i
        ? path +
          ' C' +
          (i - 0.6) * step +
          ' ' +
          y[i - 1] +
          ' ' +
          (i - 0.4) * step +
          ' ' +
          v +
          ' ' +
          i * step +
          ' ' +
          v
        : 'M0 ' + v,
    '',
  )
  return (
    <svg viewBox="0 0 1000 100" preserveAspectRatio="none" aria-hidden="true">
      <defs>
        <linearGradient id={id} x1="0" y1="0" x2="0" y2="1">
          <stop stopColor={color} stopOpacity=".36" />
          <stop offset="1" stopColor={color} stopOpacity=".015" />
        </linearGradient>
      </defs>
      <path d={d + ' V102 H0 Z'} fill={'url(#' + id + ')'} />
      <path
        d={d}
        stroke={color}
        fill="none"
        strokeWidth={mini ? 1.45 : 2.25}
        vectorEffect="non-scaling-stroke"
      />
    </svg>
  )
}

function Timeline({
  report: r,
  timed,
  logs,
}: {
  report: Report
  timed: boolean
  logs: (f: Filters) => void
}) {
  const [hover, setHover] = useState<number>()
  const s = r.series,
    top = Math.max(...s.map((b) => b.n)),
    round = 10 ** Math.floor(Math.log10(top / 4))
  const max = Math.max(4, Math.ceil(top / 4 / round) * round * 4)
  const days = r.hi - r.lo >= 86400000
  const label = (v: number) => {
    if (!timed) return '#' + num(v)
    if (!days) return stamp(v, r.hi - r.lo < 120000)
    return new Date(v).toISOString().slice(5, 10).split('-').reverse().join('.') + ' ' + stamp(v)
  }
  const x = (i: number) => (s.length === 1 ? '50%' : (100 * i) / (s.length - 1) + '%')
  const b = hover === undefined ? null : s[hover]
  const interval = (r.hi - r.lo) / s.length
  const unit = timed
    ? interval >= 60000
      ? num(interval / 60000) + ' мин'
      : interval >= 1000
        ? num(interval / 1000) + ' с'
        : num(interval) + ' мс'
    : num(interval) + ' стр.'
  return (
    <section className="card timeline">
      <div className="panelhead">
        <h2>Динамика запросов</h2>
        <small>
          {unit} {timed ? ' · UTC' : ''}
        </small>
      </div>
      <div className="legend">
        <span>
          <i />
          Запросы
        </span>
        <span>
          <i />
          Ошибки
        </span>
      </div>
      <div className="plot" onMouseLeave={() => setHover(undefined)}>
        {[0, 1, 2, 3, 4].map((i) => (
          <div key={i} className="gridline" style={{ bottom: 25 * i + '%' }}>
            <small>{num((max * i) / 4)}</small>
          </div>
        ))}
        <Curve values={s.map((b) => b.n)} max={max} color="#5cdec3" id="traffic" />
        <Curve values={s.map((b) => b.errors)} max={max} color="#ff737d" id="errors" />
        {s.map((b, i) => (
          <button
            aria-label={'Открыть журнал · ' + label(b.lo)}
            key={i}
            style={{
              left: x(i),
              width:
                (s.length > 1 && (i === 0 || i === s.length - 1) ? 50 : 100) /
                  Math.max(1, s.length - 1) +
                '%',
            }}
            onMouseEnter={() => setHover(i)}
            onFocus={() => setHover(i)}
            onBlur={() => setHover(undefined)}
            onClick={() => logs({ lo: String(b.lo), hi: String(b.hi) })}
          />
        ))}
        {s.map(
          (b, i) =>
            i % Math.ceil(s.length / (timed && !days && r.hi - r.lo >= 120000 ? 6 : 4)) === 0 && (
              <small key={i} className="tick" style={{ left: x(i) }}>
                {label(b.lo)}
              </small>
            ),
        )}
        {b && hover !== undefined && (
          <div className="cursor" style={{ left: x(hover) }}>
            <i style={{ bottom: (b.n / max) * 99 + '%' }} />
            <i style={{ bottom: (b.errors / max) * 99 + '%' }} />
            <div className="tooltip" style={hover > s.length / 2 ? { right: 10 } : { left: 10 }}>
              <b>{label(b.lo)}</b>
              <span>
                Запросы <strong>{num(b.n)}</strong>
              </span>
              <span>
                Ошибки <strong>{num(b.errors)}</strong>
              </span>
              <span>
                P95 <strong>{num(b.p95)} мс</strong>
              </span>
            </div>
          </div>
        )}
      </div>
    </section>
  )
}

export function Charts({
  report: r,
  timed,
  logs,
}: {
  report: Report
  timed: boolean
  logs: (f: Filters) => void
}) {
  const st = r.stats
  const groups = [2, 3, 4, 5, 1].filter((i) => i !== 1 || r.codes[i])
  let offset = 0
  return (
    <>
      <div className="metrics">
        {metrics.map(([key, title, Icon, color]) => {
          const values = r.series.map((b) => b[key])
          return (
            <button
              key={key}
              className={'card metric ' + (num(st[key]).length > 6 ? 'wide' : '')}
              onClick={() =>
                logs(key === 'errors' ? { code: 'errors' } : key === 'p95' ? { sort: 'slow' } : {})
              }
            >
              <span>
                <Icon size={16} color={color} />
                {title}
              </span>
              <div>
                {num(st[key])}
                {key === 'p95' && <small> мс</small>}
              </div>
              <div className="spark">
                <Curve values={values} max={Math.max(1, ...values) * 1.05} color={color} id={key} mini />
              </div>
            </button>
          )
        })}
      </div>
      <div className="charts">
        <Timeline report={r} timed={timed} logs={logs} />
        <section className="card codes">
          <div className="panelhead">
            <h2>HTTP-статусы</h2>
            <button className="icon" title="Открыть журнал" onClick={() => logs({})}>
              <ArrowUpRight />
            </button>
          </div>
          <div className="ringbox">
            <div className="ring">
              <svg viewBox="0 0 120 120">
                {groups.map((i) => {
                  const pct = (100 * (r.codes[i] || 0)) / st.n
                  const start = offset
                  offset += pct
                  return (
                    pct > 0 && (
                      <circle
                        key={i}
                        cx="60"
                        cy="60"
                        r="52"
                        pathLength="100"
                        fill="none"
                        stroke={colors[i]}
                        strokeWidth="11"
                        strokeDasharray={Math.max(pct - 0.55, pct * 0.8) + ' 100'}
                        strokeDashoffset={-start}
                        onClick={() => logs({ code: String(i) })}
                      />
                    )
                  )
                })}
              </svg>
              <div>
                <strong>{num((100 * (r.codes[2] || 0)) / st.n)}%</strong>
                <small>Успешные</small>
              </div>
            </div>
            <div className="breakdown">
              {groups.map((i) => (
                <button key={i} onClick={() => logs({ code: String(i) })}>
                  <i style={{ background: colors[i] }} />
                  {i}xx <b>{num(r.codes[i] || 0)}</b>
                </button>
              ))}
            </div>
          </div>
        </section>
      </div>
    </>
  )
}
