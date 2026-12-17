import * as React from 'react'
import {createDeferredResultVideo,createPagedResultGallery} from '../lib/deferred-result-video'
import './result-media-loading.css'
import './h3-result-card.css'

export const DeferredResultVideo=createDeferredResultVideo(React)
export const PagedResultGallery=createPagedResultGallery(React)
