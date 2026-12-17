import * as React from 'react'
import {createPortal} from 'react-dom'
import {api} from '../lib/client'
import {getProjectNavigator} from '../lib/h3-project-navigation'
import {createH3ResultDeleteButton} from '../lib/h3-result-delete'
import './h3-result-delete.css'

export const H3ResultDeleteButton=createH3ResultDeleteButton(React,{
  request:(projectId,resultId)=>api(`/projects/${projectId}/h3/results/${resultId}`,undefined,'DELETE'),
  deleted:({projectId,resultId})=>getProjectNavigator().removeResult(projectId,resultId),
  portal:createPortal,
})
