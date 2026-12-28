# Mutable module globals and synchronization

Module globals initialize before `main` in import dependency order and declaration order. They are persistent GC roots. A slot read or write is synchronized, but `counter += 1` is a read/modify/write sequence, not an atomic update. Protect every shared access with the same mutex, including readers; or use an atomic handle when only a single integer needs updating. Initialize synchronization handles before starting tasks, join tasks before destroying handles, and use `finally` to release locks on errors.

```tj
var counter: int = 0

fn increment(lock: int) -> int:
    mutexLock(lock)
    try:
        counter += 1
        return counter
    finally:
        mutexUnlock(lock)

fn main():
    let lock = mutexCreate()
    println(increment(lock))
    mutexDestroy(lock)
```

The same `lock` must be passed to every task accessing `counter`. For an atomic counter, create `let count = atomicInt(0)`, use `atomicAdd(count, 1)` and `atomicLoad(count)`, and call `atomicDestroy(count)` only after all users have joined. Atomics on a counter do not protect unrelated mutable arrays or maps.
