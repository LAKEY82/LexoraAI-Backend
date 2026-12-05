from fastapi import APIRouter, HTTPException

from app.schemas.item import Item, ItemCreate
from app.services import item_service

router = APIRouter()


@router.get("/", response_model=list[Item])
def list_items():
    return item_service.list_items()


@router.get("/{item_id}", response_model=Item)
def get_item(item_id: int):
    item = item_service.get_item(item_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Item not found")
    return item


@router.post("/", response_model=Item, status_code=201)
def create_item(payload: ItemCreate):
    return item_service.create_item(payload)
