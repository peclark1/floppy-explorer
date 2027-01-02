import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from box86 import fields, SECTION
from historical_pc import (PROFILES, HistoricalSession, config_text, custom_profile,
    hardware_record, mounts_for, new_machine, raw_master, safe_root, snapshot_machine,
    find_machines)


class HistoricalPCTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name)
        self.machines=self.root/'machines'; self.machines.mkdir()
        self.archive=self.root/'archive'; self.archive.mkdir()
        self.disk=self.archive/'disk.img'; self.disk.write_bytes(b'X'*(360*1024))
        self.other=self.archive/'disk2.img'; self.other.write_bytes(b'Y'*(360*1024))
        self.hw=PROFILES['xt']
        self.addCleanup(patch.stopall)
        patch('historical_pc.executable',return_value='/fake/86Box').start()
        patch('historical_pc.active_native_vm',return_value=False).start()
        patch('box86.active_native_vm',return_value=False).start()

    def test_profiles_generate_known_configuration(self):
        self.assertEqual(len(PROFILES),10)
        for hw in PROFILES.values():
            data=fields(config_text(hw,self.root/'system.img' if hw.capacity else None))
            self.assertEqual(data['machine','machine'],hw.machine)
            self.assertEqual(data['machine','cpu_speed'],str(hw.hz))
            self.assertEqual(data['machine','mem_size'],str(hw.ram))
            self.assertEqual(data[SECTION.casefold(),'fdd_01_type'],hw.drives[0])
            self.assertEqual(('hard disks','hdd_01_fn') in data,bool(hw.capacity))

    def test_custom_hardware(self):
        record=dict(base='xt',name='My XT',ram=512,hz=self.hw.hz,drives=['525_2dd','none'],video='mda')
        custom=custom_profile('custom',record)
        self.assertEqual(custom.ram,512)
        self.assertEqual(custom.video,'mda')
        self.assertEqual(self.hw.ram,640)
        with self.assertRaises(ValueError): custom_profile('custom',dict(record,ram=900))

    def test_boot_and_queue(self):
        sources,slots=mounts_for(self.hw,[self.disk,self.other],mode='Boot archived disk')
        self.assertEqual(slots,[(0,0),(1,1)])
        session=HistoricalSession(self.hw,sources,slots,self.machines)
        folder=session.root
        try:
            config=fields((session.vm_root/'86box.cfg').read_text())
            self.assertEqual(config[SECTION.casefold(),'fdd_01_fn'],str(session.copies[0]))
            self.assertFalse(str(self.disk) in (session.vm_root/'86box.cfg').read_text())
            self.assertEqual(session.copies[0].read_bytes(),self.disk.read_bytes())
            session.copies[0].write_bytes(b'changed')
            self.assertEqual(self.disk.stat().st_size,360*1024)
        finally: session.cleanup()
        self.assertFalse(folder.exists())

    def test_installed_boot_and_geometry(self):
        sources,slots=mounts_for(self.hw,[self.disk],mode='Boot installed hard disk')
        self.assertEqual(slots,[(0,1)])
        high=self.archive/'hd.img'; high.write_bytes(bytes(1440*1024))
        with self.assertRaises(ValueError): mounts_for(self.hw,[high])
        self.assertEqual(mounts_for(self.hw,[high],mode='Boot installed hard disk')[1],[])

    def test_master_is_never_the_writable_disk(self):
        master=self.root/'master.img'
        with master.open('wb') as f: f.truncate(self.hw.capacity)
        session=HistoricalSession(self.hw,[],[],self.machines,master=master)
        try:
            with (session.vm_root/'system.img').open('r+b') as f: f.write(b'GUEST')
            with master.open('rb') as f: self.assertEqual(f.read(5),bytes(5))
        finally: session.cleanup()
        identifier=new_machine(self.machines,self.hw,'DOS','My XT',master)
        record=find_machines(self.machines)[identifier]
        self.assertEqual(record['hardware'],hardware_record(self.hw))
        session=HistoricalSession(self.hw,[],[],self.machines,persistent=identifier)
        try:
            with (session.vm_root/'system.img').open('r+b') as f: f.write(b'HELLO')
            with self.assertRaises((ValueError,OSError)):
                HistoricalSession(self.hw,[],[],self.machines,persistent=identifier)
        finally: session.cleanup()
        with (self.machines/identifier/'system.img').open('rb') as f: self.assertEqual(f.read(5),b'HELLO')
        snapshot=snapshot_machine(self.machines,self.hw,identifier,self.root/'templates')
        with (snapshot/'system.img').open('rb') as f: self.assertEqual(f.read(5),b'HELLO')
        with (self.machines/identifier/'system.img').open('r+b') as f: f.write(b'WORLD')
        with (snapshot/'system.img').open('rb') as f: self.assertEqual(f.read(5),b'HELLO')

    def test_root_and_wrong_master(self):
        with self.assertRaises(ValueError): safe_root(self.archive/'machine',[self.archive])
        with self.assertRaises(ValueError): safe_root(self.root,[self.archive])
        with self.assertRaises(ValueError): raw_master(self.disk,self.hw)


if __name__=='__main__': unittest.main()
