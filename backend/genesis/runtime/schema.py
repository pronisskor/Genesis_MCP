"""Export public schemas without starting inference or writing application data."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from genesis.api.app import create_app


def main():
    with TemporaryDirectory() as tmp:
        app = create_app(Path(tmp) / "not-created", "schema-export-only")
        schema = app.openapi()
        app.state.queue.shutdown()
        app.state.jobs.shutdown()
    target = Path(__file__).resolve().parents[3] / "frontend/generated/openapi.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(json.dumps(schema, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print("Genesis OpenAPI schema exported.")


if __name__ == "__main__":
    main()
