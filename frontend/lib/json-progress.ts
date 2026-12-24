export async function jsonWithProgress(response:Response,progress?:(fraction:number)=>void):Promise<unknown>{
  if(!progress||!response.body)return response.json()
  const total=Number(response.headers.get('Content-Length')),reader=response.body.getReader(),decoder=new TextDecoder()
  const chunks:string[]=[]
  let received=0
  progress(0)
  try{
    while(true){
      const {done,value}=await reader.read()
      if(done)break
      received+=value.byteLength;chunks.push(decoder.decode(value,{stream:true}))
      if(total>0)progress(Math.min(.99,received/total))
    }
    chunks.push(decoder.decode())
    const value=JSON.parse(chunks.join(''))
    progress(1)
    return value
  }finally{reader.releaseLock()}
}
