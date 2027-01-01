const assert=require('node:assert/strict')
const fs=require('node:fs'),path=require('node:path')
const {createRequire}=require('node:module'),{pathToFileURL}=require('node:url')
const {ROOT,toolchain}=require('../../../scripts/mcp/toolchain.cjs')

async function main(){
  const folder=fs.mkdtempSync(path.join(ROOT,'build/sidebar-projects-'))
  const hf=JSON.parse(fs.readFileSync(path.join(ROOT,'build/mcp-capability-audit/paths.json'))).hyperframes
  const puppeteer=createRequire(fs.realpathSync(path.join(path.dirname(hf.cli),'../package.json')))('puppeteer-core')
  const source=`
    import {createRoot} from 'react-dom/client'
    import {SidebarProjects} from './frontend/components/SidebarProjects'
    import './frontend/styles.css'
    import './frontend/dark-mode.css'
    const root=createRoot(document.getElementById('root'))
    window.actions=[]
    const record=p=>window.actions.push(p.id)
    window.show=(ids='abcd',workspace='one',disabled=false)=>root.render(
      <SidebarProjects key={workspace} workspace={workspace} activeId="b" disabled={disabled}
        projects={[...ids].map(x=>({id:x.toLowerCase(),name:x}))}
        onOpen={record} onDelete={record} onRename={record}/>)
    window.show()
  `
  await toolchain().require('esbuild').build({stdin:{contents:source,loader:'tsx',resolveDir:ROOT},
    outfile:path.join(folder,'app.js'),bundle:true,jsx:'automatic',loader:{'.png':'dataurl','.woff2':'dataurl'}})
  const html=path.join(folder,'index.html')
  fs.writeFileSync(html,'<!doctype html><html data-theme="dark"><link rel="stylesheet" href="app.css"><div style="width:250px" id="root"></div><script src="app.js"></script></html>')
  const browser=await puppeteer.launch({executablePath:hf.browser,headless:true,userDataDir:path.join(folder,'profile'),args:['--disable-gpu']})
  try{
    const page=await browser.newPage()
    page.setDefaultTimeout(4000)
    page.on('pageerror',error=>console.error(error))
    const order=ids=>page.waitForFunction(expected=>Array.from(document.querySelectorAll('.sidebar-project-name'),node=>node.textContent).join('')===expected,{},ids)
    async function drag(from,to,side){
      const point=async name=>page.$eval('button[title="'+name+'"]',node=>{
        const {x,y,height}=node.getBoundingClientRect()
        return {x:x+32,y:y+height/2,h:height}
      })
      const a=await point(from),b=await point(to)
      await page.mouse.move(a.x,a.y)
      await page.mouse.down()
      await page.mouse.move(a.x,a.y+8,{steps:4})
      await page.mouse.move(b.x,b.y+(side==='before'?-1:1)*b.h/3,{steps:10})
      await page.waitForSelector('[data-insert="'+side+'"]')
      assert.equal(await page.$eval('[data-insert] .sidebar-project-name',el=>el.textContent),to)
      await page.mouse.up()
      await page.waitForSelector('[data-insert], [data-moving]',{hidden:true})
    }
    await page.goto(pathToFileURL(html).href)
    await order('abcd')
    assert(await page.$eval('.sidebar-project-name',label=>{
      const r=label.getBoundingClientRect()
      return document.elementFromPoint(r.x+1,r.y+r.height/2)===label.closest('button')
    }),'dropping across the text edge must stay on the same button')
    await drag('d','a','before')
    await order('dabc')
    await drag('a','c','after')
    await order('dbca')
    assert.deepEqual(await page.evaluate(()=>window.actions),[])
    assert.equal(await page.$eval('.current .sidebar-project-name',el=>el.textContent),'b')
    await page.click('button[title="a"]')
    assert.deepEqual(await page.evaluate(()=>window.actions),['a'])
    await page.click('.sidebar-project-menu-trigger')
    await page.waitForSelector('#sidebar-project-menu')
    await page.keyboard.press('Escape')
    await page.reload()
    await order('dbca')
    await page.evaluate(()=>window.show('eBad'))
    await order('edBa')
    await page.evaluate(()=>window.show('abcd','two',true))
    await order('abcd')
    assert.equal(await page.$eval('.sidebar-project-open',el=>el.disabled&&!el.draggable),true)
    await page.evaluate(()=>window.show('abcd','one'))
    await order('dbca')
    console.log('PASS sidebar drag up/down, drop marker, current project, click, menu, reload, add/rename/delete, workspace and disabled state')
  }finally{await browser.close()}
}
main().catch(error=>{console.error(error);process.exitCode=1})
