"""The HTTP interface: ``/api/v1`` (plan 08).

    python -m soca_fm.api --port 8001          serve (behind Caddy; listens on 127.0.0.1)
    python -m soca_fm.api openapi --write      regenerate docs/openapi.json after a change

    app        create_app(): the application, its middleware and routers
    deps       what a handler is given: the connection, who asks, the language, the page
    errors     every failure as problem JSON (RFC 9457); never a stack trace
    cache      answers kept serialised and compressed for a few seconds to an hour
    limits     requests per minute per caller
    models/    the shapes of the answers, for the OpenAPI document
    routers/   one module per group of endpoints

No SQL and no rule of the domain lives here: a handler checks its arguments, calls functions of
``soca_fm.store`` and serialises what they give. Needs the ``api`` and ``db`` extras.
"""

PREFIX = "/api/v1"
