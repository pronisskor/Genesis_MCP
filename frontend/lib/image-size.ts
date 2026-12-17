export interface ImageSize { width:number; height:number }
export type ImageRatio='1:1'|'16:9'|'4:3'|'3:2'|'2:1'|'9:16'|'3:4'|'2:3'|'1:2'
export const imageRatios:{name:string;values:ImageRatio[]}[]=[
  {name:'정사각형',values:['1:1']},
  {name:'가로',values:['16:9','4:3','3:2','2:1']},
  {name:'세로',values:['9:16','3:4','2:3','1:2']},
]
const square:ImageSize[]=[512,768,1024,1536,2048].map(n=>({width:n,height:n}))
const landscape:ImageSize[]=[[1024,576],[1280,720],[1536,864],[1792,1008],[2048,1152],[768,576],[1024,768],[1536,1152],[1792,1344],[2048,1536],[768,512],[1152,768],[1536,1024],[1920,1280],[1024,512],[1536,768],[2048,1024]].map(([width,height])=>({width,height}))
export const imagePresets:ImageSize[]=[...square,...landscape,...landscape.map(s=>({width:s.height,height:s.width}))]
export function imageRatio(width:number,height:number):string{
  if(!Number.isInteger(width)||!Number.isInteger(height)||width<=0||height<=0)return '직접 입력'
  let a=width,b=height;while(b){const rest=a%b;a=b;b=rest}
  return `${width/a}:${height/a}`
}
export function sizesForRatio(ratio:string){return imagePresets.filter(s=>imageRatio(s.width,s.height)===ratio)}
export function chooseImageRatio(ratio:ImageRatio,width:number,height:number):ImageSize{
  const area=Math.max(1,width*height)
  return sizesForRatio(ratio).reduce((best,s)=>Math.abs(Math.log(s.width*s.height/area))<Math.abs(Math.log(best.width*best.height/area))?s:best)
}
export function validImageSize(width:string,height:string,maximum=2048,alignment=16):boolean{
  return [width,height].every(v=>/^\d+$/.test(v)&&Number(v)>=256&&Number(v)<=maximum&&Number(v)%alignment===0)
}
