"""Tests for pipe.py. Uses the real recordings and a named pipe of its own, never the game's pipe."""
import base64
import collections
import ctypes
import json
import math
import os
import random
import struct
import subprocess
import sys
import threading
import time
import unittest
from ctypes import wintypes

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import pipe

RECORDINGS = os.path.join(os.environ.get("ANNO_REF", "no-reference-files"), "pipesrc/censio")
HAVE_RECORDINGS = os.path.isdir(RECORDINGS)


def recording(name):
    return os.path.join(RECORDINGS, name + ".jsonl")


def frames(name):
    with open(recording(name), encoding="utf-8") as lines:
        rows = [json.loads(line) for line in lines]
    return [base64.b64decode(row["frame"]) for row in rows if "frame" in row]


def reference_island(data):
    """Second, independent reader of an island frame: (header, entries, bytes left over)."""
    pos = 1

    def take(fmt):
        nonlocal pos
        values = struct.unpack_from("<" + fmt, data, pos)
        pos += struct.calcsize("<" + fmt)
        return values if len(values) > 1 else values[0]

    session_id, island_id, area = take("BBB")
    session = take("i")
    name = take(f"{take('B')}s").decode()
    t = take("q")
    entries = []
    for _ in range(take("i")):
        entry = dict(zip(("good", "prod", "cons", "delta", "prod_max", "cons_max", "buildings"), take("ifffffi")))
        take("ififf")  # maintenance, income, profit, two productivities
        for part in ("workforce", "building_map"):
            entry[part] = [take("ii") for _ in range(take("i"))]
        entries.append(entry)
    return (session_id, island_id, area, session, name, t), entries, len(data) - pos


def text(value):
    raw = value.encode()
    return bytes([len(raw)]) + raw


def version(number):
    return struct.pack("<Bi", 0, number)


def entry(good=2088, prod=1.0, cons=2.0, prod_max=3.0, cons_max=4.0, buildings=5, workforce=(), buildings_map=()):
    data = struct.pack("<i5f2ifi2f", good, prod, cons, prod - cons, prod_max, cons_max, buildings, 7, 8.0, 9, 1.0, 90.0)
    for pairs in (workforce, buildings_map):
        data += struct.pack("<i", len(pairs)) + b"".join(struct.pack("<ii", *pair) for pair in pairs)
    return data


def island(*entries, ids=(4, 7, 1), session=3245, name="Silvanium", t=1000, count=None):
    return (struct.pack("<4Bi", 3, *ids, session) + text(name)
            + struct.pack("<qi", t, len(entries) if count is None else count) + b"".join(entries))


class DecodeRecordings(unittest.TestCase):
    EXPECTED = {
        "long": {"version": 1, "start": 2, "end": 2, "island": 789},
        "v3-session": {"version": 1, "start": 1, "end": 1, "island": 101, "other": 9},
        "v3-trade": {"version": 1, "start": 1, "island": 300, "other": 23},
    }
    ENTRIES = {"long": 21091, "v3-session": 2752, "v3-trade": 7679}  # documented by the recordings' source

    @unittest.skipUnless(HAVE_RECORDINGS, "recordings not available")
    def test_all_frames(self):
        for name, expected in self.EXPECTED.items():
            with self.subTest(name):
                types, entries, worst_delta = collections.Counter(), 0, 0.0
                for data in frames(name):
                    message = pipe.decode(data)
                    self.assertIsNotNone(message)
                    types[message["type"]] += 1
                    if message["type"] != "island":
                        continue
                    (session_id, island_id, area, session, label, t), wanted, left = reference_island(data)
                    self.assertEqual(left, 0)
                    self.assertIsNone(pipe.decode(data[:-1]))  # every byte is needed
                    self.assertEqual(message["key"], (area << 13) | (island_id << 6) | session_id)
                    self.assertEqual((message["session"], message["name"], message["t"]), (session, label, t))
                    entries += len(wanted)
                    wanted = {e["good"]: e for e in wanted if e["good"] != 0}
                    self.assertEqual(list(message["goods"]), list(wanted))
                    for good, figures in message["goods"].items():
                        e = wanted[good]
                        self.assertEqual(figures, [e["prod"], e["cons"], e["prod_max"], e["cons_max"], e["buildings"]])
                        self.assertEqual(sum(amount for _, amount in e["building_map"]), e["buildings"])
                        worst_delta = max(worst_delta, abs(figures[0] - figures[1] - e["delta"]))
                self.assertEqual(dict(types), expected)
                self.assertEqual(entries, self.ENTRIES[name])
                self.assertLess(worst_delta, 0.001)

    @unittest.skipUnless(HAVE_RECORDINGS, "recordings not available")
    def test_known_islands(self):
        sessions = {m["key"]: m["session"] for m in map(pipe.decode, frames("long")) if m["type"] == "island"}
        self.assertEqual(collections.Counter(sessions.values()), {3245: 13, 6627: 9, 149679: 2})


class DecodeByHand(unittest.TestCase):
    def test_simple_messages(self):
        self.assertEqual(pipe.decode(version(3)), {"type": "version", "version": 3})
        self.assertEqual(pipe.decode(b"\x01" + text("Marcia")), {"type": "start", "name": "Marcia"})
        self.assertEqual(pipe.decode(b"\x02"), {"type": "end"})
        for kind in (4, 5):
            self.assertEqual(pipe.decode(bytes([kind, 0, 0, 0, 0])), {"type": "other"})

    def test_island(self):
        data = island(entry(workforce=[(1, 2)], buildings_map=[(3, 4), (5, 1)]), entry(good=2149, prod=0.5))
        self.assertEqual(pipe.decode(data), {
            "type": "island", "key": 8644, "session": 3245, "name": "Silvanium", "t": 1000,
            "goods": {2088: [1.0, 2.0, 3.0, 4.0, 5], 2149: [0.5, 2.0, 3.0, 4.0, 5]}})
        self.assertEqual(pipe.decode(island())["goods"], {})
        self.assertEqual(pipe.decode(data + b"added by a later version")["goods"], pipe.decode(data)["goods"])

    def test_bad_numbers_become_zero(self):
        data = island(entry(prod=math.nan, cons=math.inf, prod_max=-1.0, cons_max=-math.inf, buildings=-3))
        self.assertEqual(pipe.decode(data)["goods"], {2088: [0.0, 0.0, 0.0, 0.0, 0]})

    def test_entries_without_a_good_are_left_out(self):
        self.assertEqual(list(pipe.decode(island(entry(good=0), entry(good=-5), entry(good=2)))["goods"]), [2])

    def test_unusable_frames(self):
        head = entry()[:48]
        broken = {
            "empty": b"", "unknown type": b"\x06", "short version": b"\x00\x03\x00", "start without name": b"\x01",
            "name too long": b"\x01\x05abc", "island head only": b"\x03\x04", "island name cut": island()[:12],
            "count too high": island(entry(), count=2), "count huge": island(entry(), count=2**31 - 1),
            "count negative": island(entry(), count=-1), "time negative": island(t=-1),
            "map huge": island(head + struct.pack("<ii", 2**31 - 1, 0)),
            "map negative": island(head + struct.pack("<ii", -1, 0)),
            "second map negative": island(head + struct.pack("<ii", 0, -7)),
            "session id out of range": island(ids=(64, 7, 1)), "island id out of range": island(ids=(4, 128, 1)),
            "over 1 MiB": b"\x04" + bytes(pipe.MAX_FRAME),
        }
        for name, data in broken.items():
            with self.subTest(name):
                self.assertIsNone(pipe.decode(data))
        self.assertEqual(pipe.decode(b"\x04" + bytes(pipe.MAX_FRAME - 1)), {"type": "other"})

    def test_more_goods_than_there_are(self):
        self.assertEqual(len(pipe.decode(island(*[entry(good=1000 + i) for i in range(500)]))["goods"]), 500)
        self.assertIsNone(pipe.decode(island(*[entry(good=1000 + i) for i in range(501)])))

    def test_name_with_invalid_utf8(self):
        self.assertEqual(pipe.decode(b"\x01\x02\xff_"), {"type": "start", "name": "\ufffd_"})


class Fuzz(unittest.TestCase):
    def check(self, data):
        """decode() must return None or a message whose figures are all usable."""
        message = pipe.decode(data)
        if message is None or message["type"] != "island":
            return
        self.assertGreaterEqual(message["t"], 0)
        for good, figures in message["goods"].items():
            self.assertGreater(good, 0)
            for figure in figures:
                self.assertTrue(math.isfinite(figure) and figure >= 0)

    def test_random_bytes(self):
        rnd = random.Random(1)
        for _ in range(60000):
            self.check(bytes([rnd.randrange(7)]) + rnd.randbytes(rnd.randrange(200)))

    def test_every_truncation(self):
        data = island(*(entry(good=g, workforce=[(1, 2)], buildings_map=[(3, 4)]) for g in range(1, 20)))
        for size in range(len(data)):
            self.assertIsNone(pipe.decode(data[:size]))

    @unittest.skipUnless(HAVE_RECORDINGS, "recordings not available")
    def test_damaged_real_frames(self):
        rnd = random.Random(2)
        real = [f for name in DecodeRecordings.EXPECTED for f in frames(name) if len(f) > 100]
        for _ in range(20000):
            data = bytearray(rnd.choice(real))
            for _ in range(rnd.randrange(1, 8)):
                data[rnd.randrange(len(data))] = rnd.choice((0, 1, 127, 128, 255, rnd.randrange(256)))
            self.check(bytes(data[:rnd.randrange(1, len(data) + 1)] if rnd.random() < 0.3 else data))

    def test_largest_frame_is_quick(self):
        size, count = pipe.MAX_FRAME - 100, pipe.MAX_GOODS
        start = time.perf_counter()
        self.assertIsNone(pipe.decode(island(entry() * (size // 56), count=size // 56)))
        self.assertEqual(len(pipe.decode(island(entry(workforce=[(1, 1)] * (size // count // 8 - 8)) * count, count=count))["goods"]), 1)
        self.assertLess(time.perf_counter() - start, 1.0)


# ---------------------------------------------------------------- a real named pipe

kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
kernel32.CreateNamedPipeW.restype = wintypes.HANDLE
kernel32.CreateNamedPipeW.argtypes = (wintypes.LPCWSTR,) + (wintypes.DWORD,) * 6 + (wintypes.LPVOID,)
kernel32.ConnectNamedPipe.argtypes = (wintypes.HANDLE, wintypes.LPVOID)
kernel32.WriteFile.argtypes = (wintypes.HANDLE, wintypes.LPCVOID, wintypes.DWORD, wintypes.LPDWORD, wintypes.LPVOID)
kernel32.FlushFileBuffers.argtypes = (wintypes.HANDLE,)
kernel32.DisconnectNamedPipe.argtypes = (wintypes.HANDLE,)
kernel32.CloseHandle.argtypes = (wintypes.HANDLE,)
kernel32.GetCurrentProcess.restype = wintypes.HANDLE
kernel32.GetProcessHandleCount.argtypes = (wintypes.HANDLE, wintypes.LPDWORD)


def handle_count():
    count = wintypes.DWORD()
    kernel32.GetProcessHandleCount(kernel32.GetCurrentProcess(), ctypes.byref(count))
    return count.value


def in_time(function, timeout=10):
    """Runs a blocking call of the server without letting a failed test hang."""
    result = []
    thread = threading.Thread(target=lambda: result.append(function()), daemon=True)
    thread.start()
    thread.join(timeout)
    if not result:
        raise AssertionError("the test pipe did not react in time")
    return result[0]


class Server:
    """Plays the game's side: one instance, outbound, like the game serves one reader at a time."""

    def __init__(self, name):
        assert name.startswith(r"\\.\pipe\anno117_test_")
        self.handle = kernel32.CreateNamedPipeW(name, 2 | 0x80000, 8, 1, 65536, 65536, 0, None)
        if self.handle == wintypes.HANDLE(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())

    def accept(self):
        def connect():
            return bool(kernel32.ConnectNamedPipe(self.handle, None)) or ctypes.get_last_error() == 535  # already there
        if not in_time(connect):
            raise AssertionError("ConnectNamedPipe failed")

    def write(self, data):
        done = wintypes.DWORD()
        if not in_time(lambda: (kernel32.WriteFile(self.handle, data, len(data), ctypes.byref(done), None),)[0]):
            raise AssertionError("WriteFile failed")

    def send(self, *payloads):
        self.write(b"".join(struct.pack("<i", len(p)) + p for p in payloads))

    def drop(self):
        """Ends the connection after the reader has taken everything; the pipe itself stays."""
        in_time(lambda: (kernel32.FlushFileBuffers(self.handle), True)[1])
        kernel32.DisconnectNamedPipe(self.handle)

    def close(self):
        if self.handle:
            kernel32.CloseHandle(self.handle)
            self.handle = None


class ReadPipe(unittest.TestCase):
    def setUp(self):
        self.name = r"\\.\pipe\anno117_test_" + os.urandom(8).hex()
        self.messages = []
        self.reader = pipe.PipeReader(self.messages.append, pipe_name=self.name, retry=0.05)
        self.addCleanup(self.end_reader)  # cleanups run last to first: the server is closed before

    def end_reader(self):
        self.reader.stop()
        if self.reader.ident:
            self.reader.join(5)
            self.assertFalse(self.reader.is_alive())

    def serve(self):
        server = Server(self.name)
        self.addCleanup(server.close)
        return server

    def wait(self, condition, timeout=10):
        end = time.monotonic() + timeout
        while not condition():
            self.assertLess(time.monotonic(), end, f"state {self.reader.state}, {len(self.messages)} messages")
            time.sleep(0.005)

    def wait_state(self, state):
        self.wait(lambda: self.reader.state == state)

    def times(self):
        return [m["t"] for m in self.messages if m["type"] == "island"]

    def test_defaults(self):
        reader = pipe.PipeReader(print)
        self.assertEqual((reader.pipe_name, reader.state, reader.daemon), (r"\\.\pipe\anno117", "off", True))

    def test_missing_then_appears_then_gone(self):
        self.reader.start()
        time.sleep(0.3)
        self.assertEqual((self.reader.state, self.messages), ("off", []))
        server = self.serve()
        server.accept()
        self.wait_state("on")
        self.assertEqual(self.messages, [])
        server.send(version(3), island(entry()))
        self.wait(lambda: len(self.messages) == 2)
        self.assertEqual(self.messages[1], pipe.decode(island(entry())))
        server.close()
        self.wait_state("off")
        self.assertTrue(self.reader.is_alive())

    def test_busy_then_free(self):
        server = self.serve()
        other = os.open(self.name, os.O_RDONLY | os.O_BINARY)
        try:
            server.accept()
            self.reader.start()
            self.wait_state("busy")
        finally:
            os.close(other)
        time.sleep(0.2)
        self.assertEqual(self.reader.state, "busy")  # the game frees its pipe only when it next sends something
        server.drop()
        server.accept()
        self.wait_state("on")
        server.send(version(2), island())
        self.wait(lambda: len(self.messages) == 2)

    def test_closed_inside_a_frame_and_reconnect(self):
        frame = island(entry(), t=7)
        whole = struct.pack("<i", len(frame)) + frame
        self.reader.start()
        for cut in (2, 4, 5, len(whole) - 1):  # inside the length, before and inside the payload
            for polite in (True, False):
                with self.subTest(cut=cut, polite=polite):
                    self.messages.clear()
                    server = self.serve()
                    server.accept()
                    server.send(version(3), island(t=1))
                    server.write(whole[:cut])
                    if polite:
                        server.drop()
                        self.wait(lambda: self.reader.state != "on")
                        server.accept()
                        server.send(version(3), island(t=2))
                        self.wait(lambda: 2 in self.times())
                    self.wait(lambda: 1 in self.times())
                    server.close()
                    self.wait_state("off")
                    self.assertNotIn(7, self.times())

    def test_split_and_joined_frames(self):
        self.reader.start()
        server = self.serve()
        server.accept()
        stream = b"".join(struct.pack("<i", len(p)) + p for p in (version(3), island(entry(), t=1), b"", b"\x09?"))
        for i in range(len(stream)):
            server.write(stream[i:i + 1])
        largest = b"\x04" + bytes(pipe.MAX_FRAME - 1)
        server.send(largest, island(t=2), island(t=3))
        self.wait(lambda: len(self.messages) == 5)
        self.assertEqual([m["type"] for m in self.messages], ["version", "island", "other", "island", "island"])
        self.assertEqual(self.times(), [1, 2, 3])

    def test_bad_length_reconnects(self):
        self.reader.start()
        server = self.serve()
        for length in (-1, pipe.MAX_FRAME + 1, 2**31 - 1):
            with self.subTest(length):
                self.messages.clear()
                server.accept()
                server.send(version(3))
                server.write(struct.pack("<i", length))
                self.wait_state("busy")  # it has hung up and tries again; the test still holds the pipe
                server.drop()
                server.accept()
                server.send(version(3), island(t=5))
                self.wait(lambda: self.times() == [5])
                server.drop()

    def test_unsupported_version(self):
        self.reader.start()
        server = self.serve()
        server.accept()
        server.send(version(4), island(t=1), b"\x02")
        self.wait_state("version")
        time.sleep(0.2)
        self.assertEqual(self.messages, [{"type": "version", "version": 4}])
        server.send(version(3), island(t=2))  # still connected
        self.wait(lambda: self.times() == [2])
        self.assertEqual(self.reader.state, "on")

    def test_no_version_first(self):
        self.reader.start()
        server = self.serve()
        server.accept()
        server.send(island(t=1))
        self.wait_state("version")
        self.assertEqual(self.messages, [])
        server.drop()  # the next connection starts from scratch
        server.accept()
        server.send(version(3), island(t=2))
        self.wait(lambda: self.times() == [2])
        server.drop()  # and an earlier good version does not count for a new connection
        server.accept()
        server.send(island(t=3))
        self.wait_state("version")
        self.assertEqual(self.times(), [2])

    def test_consumer_errors_do_not_end_the_reader(self):
        def consumer(message):
            self.messages.append(message)
            raise RuntimeError("consumer bug")
        self.reader.on_message = consumer
        self.reader.start()
        server = self.serve()
        server.accept()
        with self.assertLogs("pipe", "ERROR"):
            server.send(version(3), island(t=1), island(t=2))
            self.wait(lambda: len(self.messages) == 3)
        self.assertEqual((self.times(), self.reader.state), ([1, 2], "on"))

    def test_no_handles_leak(self):
        self.reader.retry = 0.001
        self.reader.start()
        server = self.serve()
        before = None
        for i in range(60):
            server.accept()
            server.send(version(3), island(t=i))
            self.wait(lambda: i in self.times())
            server.drop()
            if i == 9:
                before = handle_count()
        self.assertLess(handle_count() - before, 10)

    def test_stop_ends_the_retries(self):
        self.reader.retry = 60
        self.reader.start()
        time.sleep(0.1)
        self.reader.stop()
        self.reader.join(2)
        self.assertFalse(self.reader.is_alive())

    def test_process_exit_with_a_blocked_read(self):
        """The app just ends: no hang, no crash, and the game's side sees the connection close."""
        server = self.serve()
        code = ("import sys, time; sys.path.insert(0, sys.argv[1]); import pipe\n"
                "r = pipe.PipeReader(print, pipe_name=sys.argv[2]); r.start()\n"
                "while r.state != 'on': time.sleep(0.01)\n"
                "time.sleep(0.3)")
        app = subprocess.Popen([sys.executable, "-c", code, os.path.dirname(os.path.abspath(pipe.__file__)), self.name],
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW)
        self.addCleanup(app.kill)
        server.accept()
        out, err = app.communicate(timeout=10)
        self.assertEqual((app.returncode, out, err), (0, b"", b""))
        done = wintypes.DWORD()
        self.assertFalse(kernel32.WriteFile(server.handle, b"x", 1, ctypes.byref(done), None))

    @unittest.skipUnless(HAVE_RECORDINGS, "recordings not available")
    def test_recording_through_the_pipe(self):
        self.reader.start()
        for name in DecodeRecordings.EXPECTED:
            with self.subTest(name):
                self.messages.clear()
                server = self.serve()
                server.accept()
                sent = frames(name)
                for data in sent:
                    server.send(data)
                self.wait(lambda: len(self.messages) == len(sent))
                self.assertEqual(self.messages, [pipe.decode(data) for data in sent])
                server.close()
                self.wait_state("off")


@unittest.skipUnless(HAVE_RECORDINGS, "recordings not available")
class Replay(unittest.TestCase):
    def test_function(self):
        messages = []
        pipe.replay(recording("v3-trade"), messages.append, 0)
        self.assertEqual(messages, [pipe.decode(data) for data in frames("v3-trade")])

    def test_speed(self):
        messages = []
        start = time.monotonic()
        pipe.replay(recording("v3-session"), messages.append, 600)  # recorded: 15.5 minutes
        self.assertAlmostEqual(time.monotonic() - start, 1.6, delta=0.8)
        self.assertEqual(len(messages), 113)

    def test_reader_with_source(self):
        for source in ((recording("v3-trade"), 0), [recording("v3-trade"), 100000]):
            messages = []
            reader = pipe.PipeReader(messages.append, source=source)
            reader.start()
            reader.join(20)
            self.assertFalse(reader.is_alive())
            self.assertEqual((len(messages), reader.state), (325, "on"))

    def test_reader_with_path_only_runs_in_real_time_and_stops(self):
        messages = []
        reader = pipe.PipeReader(messages.append, source=recording("v3-trade"))
        reader.start()
        time.sleep(0.5)
        reader.stop()
        reader.join(2)
        self.assertFalse(reader.is_alive())
        self.assertEqual([m["type"] for m in messages], ["version", "start"])


if __name__ == "__main__":
    unittest.main()
