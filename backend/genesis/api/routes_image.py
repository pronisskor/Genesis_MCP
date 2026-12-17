from pathlib import Path
from fastapi import APIRouter, Request
from genesis.image.assets import ImageAssets

router = APIRouter()


def catalog(ready):
    return [{'id': 'z-image-turbo', 'label': 'Z-Image', 'ready': bool(ready),
             'capabilities': {'max_reference_images': 0}}]


@router.get('/image/models')
def models(request: Request):
    root = request.app.state.settings.get().model_root
    return catalog(root and ImageAssets.discover(Path(root)).ready)
