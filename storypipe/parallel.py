"""Run independent model calls a few at a time."""
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextvars import copy_context

LIMIT = 4  # calls open at once when config.yaml has no agents.parallel


def limit(cfg):
    return max(1, int((cfg.get("agents") or {}).get("parallel") or LIMIT))


def each(fn, items, workers):
    """Yield (index, fn(item)) as calls finish, at most `workers` at once.

    After a failure no waiting item starts. Calls already running still finish and are yielded, so the
    caller can save them, then the first error is raised."""
    error = None
    with ThreadPoolExecutor(workers) as pool:
        # Threads start with an empty context, so pass ours on: usage.attribute_to lives there.
        futures = {pool.submit(copy_context().run, fn, item): i for i, item in enumerate(items)}

        def drop_waiting():
            # Not shutdown(cancel_futures=True): as_completed never hears about those and waits forever.
            for future in futures:
                future.cancel()

        try:
            for future in as_completed(futures):
                if future.cancelled():
                    continue
                if future.exception() is None:
                    yield futures[future], future.result()
                elif error is None:
                    error = future.exception()
                    drop_waiting()
        finally:  # Ctrl-C, or the caller failed while saving
            drop_waiting()
    if error is not None:
        raise error
