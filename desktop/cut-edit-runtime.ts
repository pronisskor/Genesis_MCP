import path from 'node:path'

/** Resolving local assets never imports models or downloads missing files. */
export function cutRuntimePaths(appRoot:string,resourcesRoot:string,packaged:boolean){
 const base=packaged?resourcesRoot:path.join(appRoot,'build')
 const runtime=path.join(base,'cut-edit-runtime'),tools=path.join(base,'cut-edit-tools')
 return{runtime,models:path.join(runtime,'models'),cuda:path.join(tools,'cuda'),ffmpeg:path.join(tools,'ffmpeg.exe')}
}
