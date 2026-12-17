import * as React from 'react'
import {getLanguage} from '../lib/i18n'
import {createH3GenerationProgress,type ProgressInput} from '../lib/h3-generation-progress'
import {JobElapsed} from './JobElapsed'
import './h3-generation-progress.css'

const Panel=createH3GenerationProgress(React)
export function H3GenerationProgress(props:ProgressInput&{onCancel:()=>void}){
  return React.createElement(Panel,{...props,korean:getLanguage()==='ko',Elapsed:JobElapsed})
}
