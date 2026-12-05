from app.schemas.item import Item, ItemCreate

# In-memory store; replace with a database layer in app/db.
_items: dict[int, Item] = {}
_next_id = 1


def list_items() -> list[Item]:
    return list(_items.values())


def get_item(item_id: int) -> Item | None:
    return _items.get(item_id)


def create_item(payload: ItemCreate) -> Item:
    global _next_id
    item = Item(id=_next_id, **payload.model_dump())
    _items[item.id] = item
    _next_id += 1
    return item
