"""Synthetic HTTP contract checks; no production credentials or database access."""
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import unittest
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from scv_v27.submission_import import SCHEMAS
from scv_v27.validation_engine import CATALOGUE, CHECK_INDEX, GRADING_CHECKS

TOKEN = 'synthetic-release-check-only'


def component(role, rows, width=None):
    fields = next(fields for fields in SCHEMAS[role] if width is None or len(fields) == width)
    return {'name': '123456-20261220000000SCV' + role + '.txt', 'assignment': role,
            'source': '\n'.join(['|'.join(fields), *['|'.join(row.get(field, '') for field in fields) for row in rows], '9'*20])}


class ReleaseContract(unittest.TestCase):
    def test_member_specific_evidence_in_full_custom_and_lab(self):
        rows = self.rows()
        rows.append({**rows[0], 'SCVID':'C', 'Account Number':'0003', 'Customer Date of Birth':''})
        files = [component('ABCD',rows)]
        for selected in (None,['DQ_34']):
            status, result = self.post('/api/v27/submission/validate', {'files':files,'selected':selected})
            self.assertEqual(status,200)
            group, = result['dq34']['groups']
            self.assertEqual((group['score'],group['band']),(50,'Low'))
            findings = {row['id']:row for row in result['results'][CHECK_INDEX['DQ_34']]}
            self.assertIn('Matches B. Comparison score 80; displayed group score 50.',findings['A']['cells'][4][0])
            self.assertIn('Matches C.',findings['A']['cells'][4][0])
            self.assertTrue(findings['C']['cells'][4][0].startswith('Matches A and B.'))
            self.assertNotIn('Comparison score 80',findings['C']['cells'][4][0])
            self.assertTrue(all(row['sources'] for row in findings.values()))
            self.assertEqual(result['gradingAffectedCustomers'][CHECK_INDEX['DQ_34']],0)
        status, lab = self.post('/api/v27/lab/run',{'code':'DQ_34','records':rows})
        self.assertEqual(status,200)
        self.assertTrue(lab['findings'][2]['cells'][4][0].startswith('Matches A and B.'))
        status, legacy = self.post('/api/v26/submission/validate',{'files':files,'selected':['DQ_34']})
        self.assertEqual(status,200)
        self.assertNotIn('memberEvidence',legacy['dq34']['groups'][0])

    @classmethod
    def setUpClass(cls):
        script = '''
import os, socket, uvicorn
import main
os.environ['SCV_LOOKUP_TOKEN'] = 'synthetic-release-check-only'
def lookup(batch):
    if 'E14RG' in batch.postcode_keys:
        raise main.HTTPException(503, 'Synthetic reference unavailable')
    return {'postcode_release':'2026-11', 'results':{key:'Found' for key in batch.postcode_keys}}
main.lookup = lookup
sock = socket.socket()
sock.bind(('127.0.0.1', 0))
print(sock.getsockname()[1], flush=True)
uvicorn.Server(uvicorn.Config(main.app, log_level='error')).run(sockets=[sock])
'''
        cls.server = subprocess.Popen([sys.executable, '-B', '-c', script], cwd=Path(__file__).parent,
                                      stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        line = cls.server.stdout.readline().strip()
        if not line.isdigit():
            raise RuntimeError(cls.server.stderr.read())
        cls.base = 'http://127.0.0.1:' + line
        for _ in range(100):
            try:
                with urlopen(cls.base + '/health', timeout=1) as response:
                    if response.status == 200:
                        return
            except (URLError, TimeoutError):
                time.sleep(.05)
        cls.server.terminate()
        raise RuntimeError('Synthetic API server did not become ready')

    @classmethod
    def tearDownClass(cls):
        cls.server.terminate()
        cls.server.wait(timeout=10)
        cls.server.stdout.close()
        cls.server.stderr.close()

    def post(self, path, payload, auth=True):
        headers = {'Content-Type':'application/json'}
        if auth:
            headers['Authorization'] = 'Bearer ' + TOKEN
        try:
            response = urlopen(Request(self.base+path, data=json.dumps(payload).encode(), headers=headers), timeout=20)
        except HTTPError as error:
            response = error
        with response:
            return response.status, json.load(response)

    def rows(self):
        base = {'Title':'Mr', 'Customer First Forename':'Alex', 'Customer Surname or Company Name':'Smith',
                'Customer Date of Birth':'13051980', 'Country':'France', 'Post Code':'E1 3DT',
                'Address Line 1':'1 Example Road', 'Address Line 2':'Example Town',
                'Mobile Phone Number':'001234', 'Account Status Code':'FFSTP', 'Sort Code':'001234',
                'Account Holder Indicator':'001', 'Account Balance in Sterling':'100',
                'Aggregate Balance':'100', 'Compensatable Amount':'100'}
        return [{**base, 'SCVID':scvid, 'Account Number':'000'+str(i)} for i, scvid in enumerate(['A','B'])]

    def test_catalogue_grading_and_schema(self):
        codes = [check[0] for check in CATALOGUE['checks']]
        self.assertEqual([sum(code.startswith(prefix) for code in codes) for prefix in ('DQ_', 'FFSTP_', 'TQ_')], [31,8,5])
        self.assertEqual(codes, json.loads(Path('release.json').read_text())['checks'])
        self.assertEqual({codes[i] for i in GRADING_CHECKS}, {code for code in codes if code.startswith('FFSTP_')} | {'DQ_34'})
        status, report = self.post('/api/v27/submission/validate', {'files':[component('ABCD',self.rows())]})
        self.assertEqual(status,200)
        self.assertEqual(report['checksRun'],codes)
        for field in ('results','affectedCustomers','affectedRecords','gradingAffectedCustomers','gradingAffectedRecords'):
            self.assertEqual(len(report[field]),44,field)
        self.assertTrue(report['dq34']['groups'])
        self.assertTrue(all(report['gradingAffectedCustomers'][CHECK_INDEX[code]] == 0 for code in codes if code.startswith('TQ_')))

    def test_authentication_and_v22_compatibility(self):
        files = [component('ABCD', self.rows())]
        for version in ('v26','v27'):
            self.assertEqual(self.post('/api/'+version+'/submission/validate', {'files':files}, auth=False)[0],401)
            status, result = self.post('/api/'+version+'/submission/validate', {'files':files,'selected':['DQ_7']})
            self.assertEqual(status,200)
            self.assertEqual(result['checksRun'],['DQ_7'])
            self.assertEqual(result['affected'],0)

    def test_combined_split_and_lab(self):
        rows = self.rows()
        for files in ([component('ABCD',rows,width) ] for width in (48,51)):
            self.assertEqual(self.post('/api/v27/submission/inspect',{'files':files})[0],200)
        for files in ([component('ABD',rows,width),component('C',rows)] for width in (27,29)):
            status, result = self.post('/api/v27/submission/validate',{'files':files,'selected':['DQ_34','DQ_7']})
            self.assertEqual(status,200)
            self.assertEqual(result['affectedCustomers'][CHECK_INDEX['DQ_34']],2)
        status, lab = self.post('/api/v27/lab/run',{'code':'DQ_34','records':rows})
        self.assertEqual(status,200)
        self.assertTrue(lab['findings'])

    def test_tq_partial_and_distinct_counts(self):
        rows = [{**self.rows()[0], 'National Insurance Number':value, 'Account Number':str(i), 'Aggregate Balance':str(-i-1)}
                for i,value in enumerate(['AB123456C','AC123456A','AD123456B'])]
        status, result = self.post('/api/v27/submission/validate',{'files':[component('ABCD',rows)],'selected':['TQ_01','FFSTP_2D']})
        self.assertEqual(status,200)
        self.assertTrue(result['partial'])
        self.assertTrue(result['results'][CHECK_INDEX['TQ_01']])
        self.assertEqual(result['gradingAffectedCustomers'][CHECK_INDEX['TQ_01']],0)
        self.assertEqual(result['gradingAffectedCustomers'][CHECK_INDEX['FFSTP_2D']],1)
        finding, = result['results'][CHECK_INDEX['FFSTP_2D']]
        self.assertEqual(finding['findings'][0]['submittedValues'], ['-1','-2','-3'])
        self.assertEqual(len(finding['findings'][0]['sources']),3)
        self.assertEqual(result['gradingAffectedRecords'][CHECK_INDEX['FFSTP_2D']],3)

    def test_postcode_success_and_partial(self):
        row = {**self.rows()[0], 'Country':'GB'}
        for postcode,partial in [('E1 3DT',False),('E1 4RG',True)]:
            status, result = self.post('/api/v27/submission/validate',{'files':[component('ABCD',[{**row,'Post Code':postcode}])], 'selected':['FFSTP_12','DQ_7']})
            self.assertEqual(status,200)
            self.assertEqual(result['partial'],partial)
            if partial:
                self.assertTrue(result['unverified'])
                self.assertEqual(result['gradingAffectedCustomers'][CHECK_INDEX['FFSTP_12']],0)


if __name__ == '__main__':
    unittest.main(verbosity=2)
