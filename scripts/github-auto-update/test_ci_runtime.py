"""Small archive and identity-boundary regressions; no downloads or models."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
import zipfile

import ci_runtime as c


class PublicRuntimeTests(unittest.TestCase):
    def archive(self, root, entries=None):
        path=root/'public.zip'
        with zipfile.ZipFile(path,'w') as out:
            for name,value in (entries or {'python.exe':b'exe','python313.dll':b'dll','python313.zip':b'stdlib','python313._pth':b'python313.zip\n.\n#import site\n'}).items():out.writestr(name,value)
        return path

    def test_changed_public_archive_is_rejected_before_extraction(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary);archive=self.archive(root)
            with self.assertRaises(c.u.UpdateError):c.extract_python(archive,root/'runtime')
            self.assertFalse((root/'runtime').exists())

    def test_unsafe_archive_path_or_enabled_site_is_rejected(self):
        for entries in [{'../outside':b'bad'},{'python313._pth':b'import site\n'}]:
            with TemporaryDirectory() as temporary:
                root=Path(temporary);archive=self.archive(root,entries)
                with patch.object(c,'PYTHON_SHA256',c.u.digest(archive)),self.assertRaises(c.u.UpdateError):c.extract_python(archive,root/'runtime')
                self.assertFalse((root.parent/'outside').exists())

    def test_assembly_requires_exact_five_identities_and_uses_prior_program(self):
        for mismatch in (False,True):
            with TemporaryDirectory() as temporary:
                root=Path(temporary);sdk=root/'sdk';base=root/'base'
                (sdk/'resources').mkdir(parents=True);(sdk/'locales').mkdir();(base/'resources').mkdir(parents=True)
                (sdk/'version').write_text('41.0.2');(sdk/'electron.exe').write_bytes(b'official-kernel')
                (sdk/'resources/default_app.asar').write_bytes(b'official-default');(sdk/'kernel.dll').write_bytes(b'official-library')
                (base/'Genesis.exe').write_bytes(b'prior-reviewed-exe');(base/'resources/app.asar').write_bytes(b'prior-reviewed-asar')
                archive=self.archive(root)
                expected={'version':c.u.digest(sdk/'version'),'resources/default_app.asar':c.u.digest(sdk/'resources/default_app.asar')}
                expected.update({'resources/runtime/'+name:hashlib.sha256(value).hexdigest() for name,value in [('python.exe',b'exe'),('python313.dll',b'dll'),('python313.zip',b'stdlib')]})
                if mismatch:expected['resources/runtime/python313.zip']='0'*64
                with patch.object(c,'PYTHON_SHA256',c.u.digest(archive)),patch.object(c,'kernel_sections',return_value={'text':'fixed'}):
                    if mismatch:
                        with self.assertRaises(c.u.UpdateError):c.assemble(sdk,archive,base,{'identityFiles':expected},root/'out')
                    else:
                        support=c.assemble(sdk,archive,base,{'identityFiles':expected},root/'out')
                        self.assertEqual((support/'Genesis.exe').read_bytes(),b'prior-reviewed-exe')
                        self.assertFalse((support/'resources/runtime/Lib/site-packages').exists())
                        self.assertEqual({name:c.u.digest(support/name) for name in c.IDENTITIES},expected)

    def test_different_electron_kernel_is_rejected(self):
        with TemporaryDirectory() as temporary:
            root=Path(temporary);sdk=root/'sdk';sdk.mkdir();(sdk/'version').write_text('41.0.2')
            with patch.object(c,'kernel_sections',side_effect=[{'text':'official'},{'text':'changed'}]),self.assertRaises(c.u.UpdateError):
                c.assemble(sdk,root/'unused.zip',root/'base',{},root/'out')
            self.assertFalse((root/'out/support').exists())


if __name__=='__main__':unittest.main(verbosity=2)
