import { describe, it, expect } from 'vitest'
import {readTravelBrief,writeTravelBrief,travelStops,placeMap,travelDayLabel,travelDayName,travelDayTitle,isTravelDay} from '../src/plans/travel'

describe('travel wish and route',()=>{
 it('round trips the booking and arbitrary existing wish notes',()=>{
  const notes='旧愿望\n\n- 原资料\n'
  const {brief}=readTravelBrief(notes)
  expect(readTravelBrief(notes).notes).toBe(notes)
  Object.assign(brief,{destination:'江城',days:'2',preferences:'公交',bookings:'第 2 天 14:00 已订'})
  expect(readTravelBrief(writeTravelBrief(brief,notes))).toEqual({brief,notes})
 })
 it('renders intact route rows and falls back to complete original text for older stages',()=>{
  expect(travelStops('- 上午｜长桥｜看河｜步行')).toEqual([{time:'上午',place:'长桥',activity:'看河',transit:'步行'}])
  expect(travelStops('- 上午｜长桥｜看河｜步行\n已订 14:00')).toEqual([])
  expect(new URL(placeMap('江城','A&B')).searchParams.get('keyword')).toBe('江城 A&B')
 })
 it('keeps the original day number when an older draft changes or drops it',()=>{
  const label=travelDayLabel('第二天：参观展馆')
  expect(label).toBe('第二天')
  expect(travelDayName('第二天：参观展馆')).toBe('参观展馆')
  for(const draft of ['展馆参观与返程','第 5 天 · 展馆参观与返程']){
   const title=travelDayTitle(label,travelDayName(draft))
   expect(title).toBe('第二天 · 展馆参观与返程')
   expect(isTravelDay(title)).toBe(true)
  }
  expect(travelDayTitle(label,' ')).toBe(label)
 })
})
