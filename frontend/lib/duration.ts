// Providers may supply an upper bound; the built-in LTX has none.
export const MIN_DURATION=1,MAX_DURATION=Number.POSITIVE_INFINITY
export function parseDuration(text:string,minimum=MIN_DURATION,maximum=MAX_DURATION):number|null{
  if(!/^\d+(?:\.\d*)?$/.test(text.trim()))return null
  const value=Number(text)
  return Number.isFinite(value)&&value>=minimum&&value<=maximum?value:null
}
export function stepDuration(value:number,direction:1|-1,minimum=MIN_DURATION,maximum=MAX_DURATION):number{
  const base=Number.isFinite(value)?value:minimum
  return Math.max(minimum,Math.min(maximum,Number((base+direction).toFixed(9))))
}
