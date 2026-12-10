import os

import uvicorn


def main() -> None:
    name = os.environ.get("SERVICE_NAME", "api-gateway")
    if name == "chaos-controller":
        target = "sentinel_demo.chaos_controller:app"
    elif name == "loadgen":
        target = "sentinel_demo.loadgen:app"
    else:
        target = "sentinel_demo.app:app"
    # HOST=127.0.0.1 keeps a service off the network when it runs outside a container.
    host = os.environ.get("HOST", "0.0.0.0")  # noqa: S104
    uvicorn.run(target, host=host, port=int(os.environ.get("PORT", "8000")), log_config=None,
                access_log=False)


if __name__ == "__main__":
    main()
