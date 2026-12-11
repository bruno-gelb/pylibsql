"""Remote connections never freeze other threads, and fail fast instead of hanging when the server goes silent."""

import socket
import threading
import time
from collections.abc import Iterator
from urllib.parse import urlsplit

import httpx
import pytest

import pylibsql
from pylibsql import ConnectionLostError


def test_other_threads_run_while_one_waits_for_the_write_lock(server_url: str) -> None:
    """A contended BEGIN IMMEDIATE waits on the server; meanwhile a thread ticking every 10 ms must keep ticking.
    (A client that holds the GIL during network I/O freezes it, and the writer holding the lock with it.)"""
    holder = pylibsql.connect(server_url, autocommit=True)
    waiter = pylibsql.connect(server_url, autocommit=True, check_same_thread=False)
    holder.execute("CREATE TABLE t (x)")
    holder.execute("BEGIN IMMEDIATE")
    holder.execute("INSERT INTO t VALUES (1)")

    gaps: list[float] = []
    done = threading.Event()

    def tick() -> None:
        last = time.perf_counter()
        while not done.is_set():
            time.sleep(0.01)
            now = time.perf_counter()
            gaps.append(now - last)
            last = now

    waited: list[float] = []

    def wait_for_the_lock() -> None:
        started = time.perf_counter()
        waiter.execute("BEGIN IMMEDIATE")
        waited.append(time.perf_counter() - started)
        waiter.execute("INSERT INTO t VALUES (2)")
        waiter.execute("COMMIT")

    ticker = threading.Thread(target=tick)
    writer = threading.Thread(target=wait_for_the_lock)
    ticker.start()
    writer.start()
    time.sleep(0.5)
    holder.execute("COMMIT")  # the main thread is not frozen either
    writer.join(timeout=10)
    done.set()
    ticker.join()

    assert waited and waited[0] >= 0.4  # it did wait for the lock
    assert max(gaps) < 0.2, f"a 10 ms ticker stalled for {max(gaps):.3f} s"
    assert holder.execute("SELECT count(*) FROM t").fetchone() == (2,)
    holder.close()
    waiter.close()


def test_two_writers_in_one_process_both_commit(server_url: str) -> None:
    setup = pylibsql.connect(server_url, autocommit=True)
    setup.execute("CREATE TABLE t (writer, n)")
    errors: list[BaseException] = []

    def write(name: str) -> None:
        connection = pylibsql.connect(server_url, autocommit=True)
        try:
            for n in range(15):
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("INSERT INTO t VALUES (?, ?)", (name, n))
                connection.execute("COMMIT")
        except BaseException as e:  # noqa: BLE001 (handed back to the test)
            errors.append(e)
        finally:
            connection.close()

    writers = [threading.Thread(target=write, args=(name,)) for name in ("a", "b")]
    for writer in writers:
        writer.start()
    for writer in writers:
        writer.join(timeout=30)
    assert errors == []
    assert setup.execute("SELECT writer, count(*) FROM t GROUP BY writer ORDER BY writer").fetchall() == [
        ("a", 15),
        ("b", 15),
    ]
    setup.close()


class BlackHoleProxy:
    """A TCP proxy to the server that can go silent: while `silent`, what clients send is swallowed, so a request
    gets no answer, as when a network path dies without closing the connection."""

    def __init__(self, upstream: tuple[str, int]) -> None:
        self.upstream = upstream
        self.silent = False
        self._listener = socket.create_server(("127.0.0.1", 0))
        self.port = self._listener.getsockname()[1]
        self._sockets: list[socket.socket] = [self._listener]
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                client, _ = self._listener.accept()
            except OSError:
                return
            server = socket.create_connection(self.upstream)
            self._sockets += [client, server]
            threading.Thread(target=self._pump, args=(client, server, True), daemon=True).start()
            threading.Thread(target=self._pump, args=(server, client, False), daemon=True).start()

    def _pump(self, source: socket.socket, target: socket.socket, from_client: bool) -> None:
        try:
            while data := source.recv(65536):
                if not (from_client and self.silent):
                    target.sendall(data)
        except OSError:
            pass
        finally:
            for end in (source, target):
                try:
                    end.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def close(self) -> None:
        for sock in self._sockets:
            sock.close()


@pytest.fixture
def proxy(server_url: str) -> Iterator[BlackHoleProxy]:
    url = urlsplit(server_url)
    proxy = BlackHoleProxy((url.hostname or "127.0.0.1", url.port or 80))
    yield proxy
    proxy.close()


def test_a_silent_server_times_out_and_the_connection_recovers(proxy: BlackHoleProxy) -> None:
    client = httpx.Client()
    connection = pylibsql.connect(
        f"http://127.0.0.1:{proxy.port}", autocommit=True, http_timeout=httpx.Timeout(1.0), http_client=client
    )
    connection.execute("CREATE TABLE t (x)")
    connection.execute("BEGIN")  # a read transaction: an abandoned write lock would hold up the server for 5 s
    connection.execute("SELECT count(*) FROM t")
    assert connection.in_transaction

    proxy.silent = True
    started = time.perf_counter()
    with pytest.raises(ConnectionLostError):
        connection.execute("INSERT INTO t VALUES (2)")
    assert time.perf_counter() - started < 3.0  # the 1 s read timeout, not forever

    proxy.silent = False
    assert not connection.in_transaction  # the transaction went with the stream
    assert connection.execute("SELECT count(*) FROM t").fetchone() == (0,)  # a new stream: works again
    connection.close()
    client.close()


def test_an_unreachable_server_fails_fast() -> None:
    with socket.create_server(("127.0.0.1", 0)) as placeholder:
        port = placeholder.getsockname()[1]  # a port nothing listens on once this closes
    connection = pylibsql.connect(f"http://127.0.0.1:{port}", http_timeout=httpx.Timeout(1.0))
    started = time.perf_counter()
    with pytest.raises(ConnectionLostError):
        connection.execute("SELECT 1")
    assert time.perf_counter() - started < 3.0
    connection.close()
