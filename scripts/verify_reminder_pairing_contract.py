"""No-network contract test: Flask pairing, browser paste, and APK Java policy."""
import argparse
from html.parser import HTMLParser
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
from unittest.mock import patch

def main():
    root=Path(__file__).resolve().parents[1]
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--backend-root',type=Path,default=root)
    parser.add_argument('--native-source',type=Path,default=root/'android/reminders/java/com/ennoic/app/reminders/PairingCodePolicy.java')
    args=parser.parse_args()
    backend=args.backend_root.resolve(strict=True)
    source=args.native_source.resolve(strict=True)
    java=Path(os.environ['LOCALAPPDATA'])/'EnnoicAndroidToolchain/jdk-17.0.21.1+2/bin'
    sys.path[:0]=[str(backend),str(backend/'tests')]
    # Any accidentally selected provider or production HTTP path fails the test.
    with patch('requests.sessions.Session.request',side_effect=AssertionError('Network forbidden in contract test')):
        from test_reminders import ReminderTests
        fixture=ReminderTests(methodName='runTest')
        try:
            fixture.setUp()
            class CodeInput(HTMLParser):
                attributes = None
                def handle_starttag(self, tag, attrs):
                    values = dict(attrs)
                    if tag == 'input' and values.get('name') == 'code':
                        self.attributes = values
            form=fixture.client.get('/reminders/pair')
            assert form.status_code==200
            parser=CodeInput();parser.feed(form.get_data(as_text=True))
            assert parser.attributes is not None
            attributes=parser.attributes
            samples=[]
            for _ in range(32):
                response=fixture.client.post('/api/reminders/native/pair/start',json={'fcm_token':'fixture-token-no-real-delivery'})
                assert response.status_code==200
                pair=response.json
                assert pair['expires']==fixture.at+300
                pasted=pair['code'][:int(attributes['maxlength'])]
                assert pasted==pair['code'], 'Browser input truncates the native pairing code'
                assert int(attributes['minlength'])==len(pasted)
                assert re.fullmatch(attributes['pattern'],pasted)
                approval=fixture.client.post('/reminders/pair',data={'code':pasted,'approve':'yes'})
                assert approval.status_code==200 and b'Approval saved.' in approval.data
                claim=fixture.client.post('/api/reminders/native/pair/claim',json={**pair,'native_consent':True,
                    'capabilities':{'notifications':True,'telecom':True,'calls':True,'full_screen':False}})
                assert claim.status_code==200
                for now,expected in ((fixture.at,True),(fixture.at+299,True),(fixture.at+300,False)):
                    samples.append(f"{pair['code']}|{pair['expires']}|{now}|{str(expected).lower()}")
            samples.append('A1B2C3D4|400|100|false')
        finally:
            fixture.doCleanups()
    harness='''package com.ennoic.app.reminders;
import java.io.*;
public final class PairingContract {
  public static void main(String[] args) throws Exception {
    BufferedReader input=new BufferedReader(new InputStreamReader(System.in));
    String line; int count=0;
    while((line=input.readLine())!=null){
      String[] value=line.split("\\\\|");
      boolean expected=Boolean.parseBoolean(value[3]);
      if(PairingCodePolicy.available(value[0],Long.parseLong(value[1]),Long.parseLong(value[2]))!=expected)
        throw new AssertionError("Backend/native pairing contract mismatch at case "+count);
      count++;
    }
    System.out.println("Native pairing policy: "+count+" contract cases passed.");
  }
}'''
    with tempfile.TemporaryDirectory(prefix='ennoic-pair-contract-') as folder:
        destination=Path(folder);harness_file=destination/'PairingContract.java'
        harness_file.write_text(harness)
        subprocess.run([str(java/'javac.exe'),'-d',str(destination),str(source),str(harness_file)],check=True,capture_output=True,timeout=30)
        result=subprocess.run([str(java/'java.exe'),'-Xmx64m','-XX:+UseSerialGC','-cp',str(destination),'com.ennoic.app.reminders.PairingContract'],input='\n'.join(samples)+'\n',text=True,capture_output=True,timeout=30)
        if result.returncode:
            if 'Backend/native pairing contract mismatch' not in result.stderr:
                raise RuntimeError('Native harness failed before the contract assertion.')
            print('FAIL: a current backend pairing reply was rejected by the unchanged native policy.')
            return 1
        print(result.stdout.strip())
        print('Browser paste, approval and native claim: 32 full fixture flows passed.')
    return 0

if __name__=='__main__':sys.exit(main())
