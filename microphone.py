"""Capture only during dictation. Bridge the CLI startup gap in memory."""
import queue
import socket
import time

import psutil
import sounddevice as sd


class Microphone:
    RATE = 16000
    BLOCK = 320  # 20 ms of signed 16-bit mono PCM
    LEAD_IN = bytes(BLOCK * 2 * 10)
    # Flush the last word into the live transcript before agy rewrites it.
    # Send silence in one burst, never extend microphone capture.
    TAIL = bytes(RATE * 2)

    def __init__(self):
        self.pending = queue.SimpleQueue()
        self.server = socket.socket()
        self.peer = None
        self.stream = None
        self.sent_until = None

    def start(self):
        self.stream = sd.RawInputStream(samplerate=self.RATE, channels=1, dtype='int16',
                                        latency='low', blocksize=self.BLOCK, callback=self._capture)
        self.stream.start()
        self.started = time.monotonic()
        self.server.bind(('127.0.0.1', 0))
        self.server.listen(1)
        self.server.setblocking(False)
        self.address = f'127.0.0.1:{self.server.getsockname()[1]}'

    def _capture(self, samples, frames, timing, status):
        # PortAudio reuses this memory immediately after the callback returns.
        self.pending.put(bytes(samples))

    def _connect(self, pid):
        try:
            client, address = self.server.accept()
        except BlockingIOError:
            return
        self.peer = client
        # Only send sound to this session's CLI, not another local client.
        connections = psutil.Process(pid).net_connections(kind='tcp4')
        if not any(c.laddr == address and c.raddr == self.server.getsockname() for c in connections):
            client.close()
            self.peer = None
            return
        self.server.close()
        client.settimeout(.1)
        client.sendall(self.LEAD_IN)

    def pump(self, pid):
        if self.peer is None:
            self._connect(pid)
            if self.peer is None:
                return False
        if self.sent_until is not None:
            return time.monotonic() >= self.sent_until
        # Drain buffered speech faster than real time without blocking the UI.
        for _ in range(12):
            try:
                block = self.pending.get_nowait()
            except queue.Empty:
                if self.stream is None and self.pending.empty():
                    self.peer.sendall(self.TAIL)
                    self.sent_until = time.monotonic() + .22
                break
            self.peer.sendall(block)
        return False

    def stop(self):
        if self.stream is not None:
            # The sender can only declare the queue drained after callbacks stop.
            self.stream.close()
            self.stream = None

    def close(self):
        self.stop()
        self.server.close()
        if self.peer is not None:
            self.peer.close()
