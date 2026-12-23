import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import time
import unittest
from unittest.mock import patch

from eagle import playback_cache as pc

K1 = "1"*64
K2 = "2"*64


class CacheTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(dir="/dev/shm",prefix="eagle-cache-test-")
        self.base = Path(self.tmp.name)
        self.cache = pc.Cache(self.base,max_bytes=8*pc.MIB,reserve=0,ttl=.12,interval=.02)
        self.addCleanup(self.tmp.cleanup)
        self.addCleanup(self.cache.close)

    def populate(self,key,body=b"x"):
        (self.base/(key+".mp4")).write_bytes(body)
        with self.cache.mutex:
            self.cache.entries[key]=[len(body),time.monotonic(),0]

    def test_idle_deleted_active_response_preserved(self):
        self.populate(K1,b"abc")
        with self.cache.get(K1) as reader:
            time.sleep(.2)
            self.assertTrue((self.base/(K1+".mp4")).exists())
            self.assertEqual(reader.read(),b"abc")
        deadline=time.monotonic()+1
        while (self.base/(K1+".mp4")).exists() and time.monotonic()<deadline:
            time.sleep(.03)
        self.assertFalse((self.base/(K1+".mp4")).exists())

    def test_lifetime_lock_and_stale_startup_cleanup(self):
        self.populate(K1)
        (self.base/(K2+".part")).write_bytes(b"partial")
        other=pc.Cache(self.base)
        try:
            self.assertIsNone(other.lockfd)
            self.assertTrue((self.base/(K1+".mp4")).exists())
            self.assertTrue((self.base/(K2+".part")).exists())
        finally:other.close()
        self.cache.close()
        (self.base/(K1+".mp4")).write_bytes(b"stale")
        (self.base/"unrelated").write_bytes(b"preserve")
        newer=pc.Cache(self.base)
        try:
            self.assertIsNotNone(newer.lockfd)
            self.assertFalse((self.base/(K1+".mp4")).exists())
            self.assertFalse((self.base/(K2+".part")).exists())
            self.assertTrue((self.base/"unrelated").exists())
        finally:newer.close()

    def test_budget_reserve_and_active_response_not_evicted(self):
        self.populate(K1,b"x"*(3*pc.MIB))
        with self.cache.get(K1):
            with patch.object(pc,"_available_memory",return_value=32*pc.MIB):
                with self.cache.mutex:
                    self.assertEqual(self.cache._budget_locked(7*pc.MIB),5*pc.MIB)
                self.assertTrue((self.base/(K1+".mp4")).exists())
            with patch.object(pc,"_available_memory",return_value=0):
                with self.cache.mutex:
                    self.assertEqual(self.cache._budget_locked(1),0)
        with patch.object(pc,"_available_memory",return_value=32*pc.MIB):
            with self.cache.mutex:
                self.assertEqual(self.cache._budget_locked(7*pc.MIB),8*pc.MIB)
        self.assertFalse((self.base/(K1+".mp4")).exists())

    def test_no_ssd_fallback(self):
        cache=pc.Cache(Path("/tmp")/"eagle-cache-test-should-not-exist")
        self.assertIsNone(cache.lockfd)
        cache.close()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe") and shutil.which("prlimit"),"ffmpeg/prlimit unavailable")
    def test_actual_audio_remux_and_immutable_source(self):
        source=self.base/"source.mov"
        subprocess.run(["ffmpeg","-nostdin","-y","-v","error","-f","lavfi","-i","color=c=red:s=32x32:r=2:d=1","-f","lavfi","-i","sine=frequency=440:sample_rate=8000:duration=1","-c:v","libx264","-threads:v","1","-c:a","pcm_alaw","-f","mov",str(source)],check=True,timeout=10,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        before=source.read_bytes()
        with source.open("rb") as file,patch.object(pc,"_available_memory",return_value=32*pc.MIB):
            with self.cache.remux(K1,file,os.fstat(file.fileno())) as reader:
                self.assertGreater(len(reader.read()),0)
                dest=self.base/(K1+".mp4")
                codec=subprocess.check_output(["ffprobe","-v","error","-select_streams","a:0","-show_entries","stream=codec_name","-of","default=nw=1:nk=1",str(dest)],timeout=5).strip()
                self.assertEqual(codec,b"aac")
            with self.cache.remux(K2,file,os.fstat(file.fileno()),video_only=True) as reader:
                self.assertGreater(len(reader.read()),0)
                codec=subprocess.check_output(["ffprobe","-v","error","-select_streams","a:0","-show_entries","stream=codec_name","-of","default=nw=1:nk=1",str(self.base/(K2+".mp4"))],timeout=5).strip()
                self.assertEqual(codec,b"")

        self.assertEqual(source.read_bytes(),before)
        self.assertFalse((self.base/(K1+".part")).exists())

    def test_failed_conversion_removes_partial(self):
        source=self.base/"source.bin";source.write_bytes(b"x"*100)
        def fail(*a,**k):
            (self.base/(K1+".part")).write_bytes(b"bad")
            return subprocess.CompletedProcess(a,1)
        with source.open("rb") as file,patch.object(pc,"_available_memory",return_value=32*pc.MIB),patch.object(pc.shutil,"which",return_value="/usr/bin/prlimit"),patch.object(pc.subprocess,"run",side_effect=fail):
            with self.assertRaises(pc.Error):
                self.cache.remux(K1,file,os.fstat(file.fileno()))
        self.assertFalse((self.base/(K1+".part")).exists())
        self.assertFalse((self.base/(K1+".mp4")).exists())


if __name__=="__main__":
    unittest.main()

