import '../genesis-logo.css'

const source=new URL('../assets/genesis-logo.png',import.meta.url).href

/** Display the supplied G symbol without redrawing or changing its source PNG. */
export function GenesisLogo({decorative=false}:{decorative?:boolean}){
  return <span className="brand-mark genesis-logo" role={decorative?undefined:'img'} aria-label={decorative?undefined:'Genesis'} aria-hidden={decorative||undefined}>
    <svg viewBox="260 160 760 760" aria-hidden="true" focusable="false"><image href={source} width="1254" height="1254"/></svg>
  </span>
}
