# Contributing

Please install [Poetry](https://python-poetry.org/) and run `poetry install --no-root` before starting your branch.
libraryapi is a free and open-source project that welcomes contributions from everyone. Make sure to run `pre-commit install` before commit, so code will be ok to be reviewed.

## Using Docker

If you don't want to install all the Python dependencies, you can use a Docker container and edit the Python files directly, checking the changes on the browser at http://0.0.0.0:8000/docs. To do this you need to use the `docker-compose.yml` and to run:

`docker-compose up --build`

## Tests

`poetry run pytest` runs the unit tests. They need no network: the replies of
real Pergamum servers are saved in `tests/fixtures`, and they are what CI runs.

`poetry run pytest -m integration -v` calls real Pergamum servers of several
universities. They are left out of CI on purpose, because servers can block,
time out or drop the SOAP web service at any moment. Run them by hand from time
to time to check which servers still work with this API.
