# Factory Todo

Factory Todo is a local to-do list. Add a plain-text title, use the checkbox to
mark a todo complete or incomplete, and delete individual todos. Todo data
persists across page reloads and app restarts.

Run the app with Python 3.9 or later.

```sh
python3 app.py --port 8000
```

Open http://127.0.0.1:8000 in a browser. Use Ctrl-C to stop the app. You can
pass `--port 0` to let the app choose a free port. Read the assigned port
from the JSON startup line. The server binds to `127.0.0.1`.

The app stores todos in `.local/todos.sqlite3`, an ignored file under the
project directory. To try the app with a disposable database, pass
`--data-path` with a path in a temporary directory. Use that same path across
process restarts to verify persistence.

Run the same compile, unit, loopback HTTP and CLI smoke coverage as the
GitHub Actions workflow.

```sh
python3 -m compileall -q app.py tests
python3 -m unittest discover -s tests -v
python3 tests/smoke.py
```

The HTTP and startup checks need permission to open loopback sockets. They use
temporary storage. The factory runs its protected recipe to collect acceptance
evidence for the candidate.
