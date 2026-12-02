export const travelFields = [
  { key: 'destination', label: '目的地', hint: '城市或地区' },
  { key: 'days', label: '出行天数', hint: '例如 2 天，周六出发' },
  { key: 'preferences', label: '地点与偏好', hint: '想去哪里、交通方式、同行人数与节奏' },
  { key: 'bookings', label: '已订行程与固定安排', hint: '例如第 2 天 14:00 已预约入馆' },
] as const

type Field = typeof travelFields[number]['key']
export type TravelBrief = Record<Field, string>

export function readTravelBrief(markdown: string) {
  const brief: TravelBrief = { destination: '', days: '', preferences: '', bookings: '' }
  const lines = markdown.split('\n')
  if (lines[0] !== '## 出行条件' || !travelFields.every((field, index) => lines[index+1]?.startsWith('- '+field.label+'：'))) {
    return { brief, notes: markdown }
  }
  travelFields.forEach((field, index) => { brief[field.key] = lines[index+1]!.slice(field.label.length+3) })
  const rest = lines.slice(travelFields.length+1)
  if (rest[0] === '') rest.shift()
  return { brief, notes: rest.join('\n') }
}

export function writeTravelBrief(brief: TravelBrief, notes: string) {
  if (!Object.values(brief).some(Boolean)) return notes
  return ['## 出行条件', ...travelFields.map(field => '- '+field.label+'：'+brief[field.key]), '', notes].join('\n')
}

export function travelDayLabel(title: string) {
  return title.match(/^第\s*[0-9一二三四五六七八九十百]+\s*天/)?.[0] ?? ''
}

export const isTravelDay = (title: string) => Boolean(travelDayLabel(title))

export function travelDayName(title: string) {
  const label = travelDayLabel(title)
  return label ? title.slice(label.length).replace(/^\s*[·:：—-]?\s*/, '') : title
}

export function travelDayTitle(label: string, name: string) {
  return name.trim() ? `${label} · ${name.trim()}` : label
}
export type TravelStop = { time:string; place:string; activity:string; transit:string }
export function travelStops(body: string): TravelStop[] {
  const stops:TravelStop[] = []
  for (const line of body.split('\n').filter(line => line.trim())) {
    const parts = line.trim().replace(/^[-*]\s+/, '').split('｜').map(part=>part.trim())
    if (parts.length !== 4 || !parts[0] || !parts[1]) return []
    stops.push({ time:parts[0], place:parts[1], activity:parts[2]!, transit:parts[3]! })
  }
  return stops
}
export function placeMap(destination:string, place:string) {
  return 'https://uri.amap.com/search?keyword='+encodeURIComponent([destination.trim(),place.trim()].filter(Boolean).join(' '))
}
