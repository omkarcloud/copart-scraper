"""Use the scraper straight from Python, no server needed.

    python main.py

Each call validates its params with the same schema the API uses (so the
defaults apply) and returns the same JSON the API does, except that a list
keeps its `pagination` block instead of next / previous links. The results
are written to output/*.json.
"""
import json
import os

from copart import api, schemas
from schema_fields import load_query

os.makedirs("output", exist_ok=True)


def run(schema_cls, impl, **params):
    data, error = load_query(schema_cls, {k: str(v) for k, v in params.items()})
    if error:
        raise ValueError(error)
    return impl(**data)


def save(name, data):
    path = os.path.join("output", name)
    with open(path, "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    print(f"saved {path}")


if __name__ == "__main__":
    # one lot's full record: specs, odometer, damage, title, bids, photos, AutoCheck and condition report
    save("lots_details.json", run(schemas.LotSchema, api.lots_details, lot='76493876'))

    # the makes and models Copart suggests as you type "tes"
    save("lots_suggestions.json", run(schemas.LotsSuggestionsSchema, api.lots_suggestions, query='tes'))

    # every Tesla Model 3 for sale, 100 lots per page, soonest sale first
    save("lots_search.json", run(schemas.LotsSearchSchema, api.lots_search, query='tesla model 3'))
