// A scoped CSS overlay for H3 cards in the preserved SDK.
const fs=require('node:fs'),path=require('node:path'),crypto=require('node:crypto');
const ROOT=path.resolve(__dirname,'../..');
async function prepare(root){
 const dist=path.join(root,'dist'),htmlFile=path.join(dist,'index.html');
 const css=fs.readFileSync(path.join(ROOT,'frontend/components/h3-result-card.css'));
 fs.copyFileSync(path.join(ROOT,'frontend/components/h3-result-card.css'),path.join(dist,'assets/h3-result-card.css'));
 const html=fs.readFileSync(htmlFile,'utf8');
 if(!html.includes('data-h3-compact-results'))fs.writeFileSync(htmlFile,html.replace('</head>','<link data-h3-compact-results rel="stylesheet" href="./assets/h3-result-card.css"></head>'));
 return {h3_only:true,css_sha256:crypto.createHash('sha256').update(css).digest('hex'),generation_code_changed:false};
}
module.exports={prepare};
