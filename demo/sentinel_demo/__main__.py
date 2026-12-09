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
    uvicorn.run(target, host="0.0.0.0", port=int(os.environ.get("PORT", "8000")), log_config=None,  # noqa: S104
                access_log=False)


if __name__ == "__main__":
    main()
