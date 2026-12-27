# interfaces/loop.py — an event loop whose listening doors stay open.
#
# On Windows, asyncio closes a listening socket for good after ONE failed accept. Here a failed
# accept is just that: the next one is waited for. Copied from Python 3.12's
# BaseProactorEventLoop._start_serving with that one change.
import asyncio
import sys


def _patient_loop():
    class Loop(asyncio.ProactorEventLoop):
        def _start_serving(self, protocol_factory, sock, sslcontext=None, server=None, backlog=100,
                           ssl_handshake_timeout=None, ssl_shutdown_timeout=None):
            def again():
                if sock.fileno() != -1 and not self.is_closed():
                    wait_for_next()

            def wait_for_next(f=None):
                try:
                    if f is not None:
                        try:
                            conn, addr = f.result()
                        except OSError as e:
                            if sock.fileno() == -1:       # closed on purpose
                                return
                            print(f"[Jarvis] a connection failed ({type(e).__name__} {getattr(e, 'winerror', '')}); still listening")
                        else:
                            protocol = protocol_factory()
                            if sslcontext is not None:
                                self._make_ssl_transport(conn, protocol, sslcontext, server_side=True, extra={"peername": addr},
                                                         server=server, ssl_handshake_timeout=ssl_handshake_timeout,
                                                         ssl_shutdown_timeout=ssl_shutdown_timeout)
                            else:
                                self._make_socket_transport(conn, protocol, extra={"peername": addr}, server=server)
                    if self.is_closed():
                        return
                    f = self._proactor.accept(sock)
                except OSError as e:
                    if sock.fileno() != -1:               # the network is down for a moment
                        print(f"[Jarvis] cannot listen just now ({type(e).__name__}); trying again")
                        self.call_later(1, again)
                except asyncio.CancelledError:
                    sock.close()
                else:
                    self._accept_futures[sock.fileno()] = f
                    f.add_done_callback(wait_for_next)

            self.call_soon(wait_for_next)
    return Loop()


def run(main) -> None:
    """asyncio.run, with doors that stay open on Windows."""
    if sys.platform != "win32":
        asyncio.run(main)
        return
    with asyncio.Runner(loop_factory=_patient_loop) as runner:
        runner.run(main)
