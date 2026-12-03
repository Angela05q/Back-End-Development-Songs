import json
from pathlib import Path
from threading import RLock

from flask import jsonify, request

from . import app

with (Path(__file__).parent / "data" / "songs.json").open() as source:
    seed = json.load(source)

import os
from pymongo import MongoClient
uri = os.environ.get("MONGODB_URI")
host = os.environ.get("MONGODB_SERVICE")
collection = MongoClient(uri or f"mongodb://{host}").songs.songs if uri or host else None
if collection is not None:
    collection.create_index("id", unique=True)
    for song in seed:
        collection.update_one({"id": song["id"]}, {"$setOnInsert": song}, upsert=True)

items = {record["id"]: record for record in seed}
lock = RLock()


def find(id):
    if collection is None:
        return items.get(id)
    return collection.find_one({"id": id}, {"_id": False})


@app.get("/health")
def health():
    return jsonify(status="OK")


@app.get("/count")
def count():
    return jsonify(length=len(items) if collection is None else collection.count_documents({}))


@app.get("/song")
def list_items():
    with lock:
        result = list(items.values()) if collection is None else list(collection.find({}, {"_id": False}))
        return jsonify(result)


@app.get("/song/<int:id>")
def get_item(id):
    result = find(id)
    return (jsonify(result), 200) if result is not None else (jsonify(message="Not found"), 404)


@app.post("/song")
def create_item():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or type(payload.get("id")) is not int:
        return jsonify(message="An integer id is required"), 400
    id = payload["id"]
    with lock:
        if collection is not None:
            result = collection.update_one({"id": id}, {"$setOnInsert": payload}, upsert=True)
            duplicate = result.upserted_id is None
        else:
            duplicate = id in items
            if not duplicate:
                items[id] = payload
        if duplicate:
            return jsonify(Message=f"song with id {id} already present"), 302
        return jsonify(payload), 201


@app.put("/song/<int:id>")
def update_item(id):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict) or "_id" in payload:
        return jsonify(message="A JSON object is required"), 400
    with lock:
        current = find(id)
        if current is None:
            return jsonify(message="Not found"), 404
        updated = {**current, **payload, "id": id}
        if collection is None:
            items[id] = updated
        else:
            result = collection.replace_one({"id": id}, updated)
            if result.matched_count == 0:
                return jsonify(message="Not found"), 404
        return jsonify(updated)


@app.delete("/song/<int:id>")
def delete_item(id):
    with lock:
        deleted = items.pop(id, None) is not None if collection is None else collection.delete_one({"id": id}).deleted_count > 0
        return ("", 204) if deleted else (jsonify(message="Not found"), 404)
