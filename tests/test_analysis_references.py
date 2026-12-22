import unittest
from monitor.analysis_references import AnalysisReferences


class AnalysisReferenceTests(unittest.TestCase):
    def setUp(self):
        self.a='a'*64
        self.b='b'*64
        self.u='c'*64
        self.events=[{'event_key':self.b,'verified_fact':'B'},{'event_key':self.a,'verified_fact':'A'}]
        self.policy={'unresolved':[{'event_key':self.u,'title':'Unverified'}], 'companies':{'CAT':{'blocking_keys':[self.u]}}}
        self.refs=AnalysisReferences(self.events,self.policy)
        self.result={'change_event_keys':['V1'],'assessments':[{'ticker':'CAT','event_keys':['V0','V1'],'impulse_event_key':'V1','blocking_event_keys':['U0']}]}

    def test_roundtrip_exact_canonical_ids_and_immutable_inputs(self):
        refs=self.refs
        self.assertEqual([x['event_key'] for x in refs.events(self.events)],['V1','V0'])
        self.assertEqual(refs.new_keys([self.b]),['V1'])
        coverage=refs.coverage({'company_information':self.policy})['company_information']
        self.assertEqual(coverage['unresolved'][0]['event_key'],'U0')
        self.assertEqual(coverage['companies']['CAT']['blocking_keys'],['U0'])
        self.assertEqual(self.policy['unresolved'][0]['event_key'],self.u)
        out=refs.decode(self.result)
        self.assertEqual(out['change_event_keys'],[self.b])
        self.assertEqual(out['assessments'][0]['event_keys'],[self.a,self.b])
        self.assertEqual(out['assessments'][0]['impulse_event_key'],self.b)
        self.assertEqual(out['assessments'][0]['blocking_event_keys'],[self.u])
        self.assertEqual(self.result['assessments'][0]['event_keys'],['V0','V1'])

    def test_gate_does_not_expose_cached_aliases_or_unknown_keys(self):
        out=self.refs.gate({'verdict':{'action':'ANALYZE','basis':'NEW_EVIDENCE','reason':'E38 verified','evidence_keys':[self.b,'expired'],'blocking_keys':[self.u]},'coverage_evidence_keys':[self.a],'resolved_blockers':[{'status':'duplicate','event_key':'expired','verified_duplicate_of':self.b}]})
        self.assertEqual(out['verdict']['evidence_keys'],['V1'])
        self.assertEqual(out['verdict']['blocking_keys'],['U0'])
        self.assertNotIn('reason',out['verdict'])
        self.assertEqual(out['coverage_evidence_keys'],['V0'])
        self.assertEqual(out['resolved_blockers'][0]['evidence_key'],'V1')

    def test_prior_only_current_verified_references_and_no_old_alias_prose(self):
        prior={'active_event_keys':[self.a,'expired'], 'reason':'V1 history', 'assessments':[{'event_keys':['expired',self.b],'impulse_event_key':'expired','blocking_event_keys':[self.u]}]}
        out=self.refs.prior(prior)
        self.assertEqual(out['active_event_keys'],['V0'])
        self.assertEqual(out['assessments'][0]['event_keys'],['V1'])
        self.assertIsNone(out['assessments'][0]['impulse_event_key'])
        self.assertNotIn('V1',out['reason'])
        self.assertIn('expired',prior['active_event_keys'])

    def test_never_accept_unresolved_gate_or_invented_refs_as_verified(self):
        for bad in ('E38','U0','V999',self.a,'CAT',{'wrong':'V1'}):
            with self.subTest(bad=bad):
                for field in ('event_keys','impulse_event_key','change_event_keys'):
                    r={'change_event_keys':['V1'],'assessments':[dict(self.result['assessments'][0])]}
                    if field=='change_event_keys':r[field]=[bad]
                    else:r['assessments'][0][field]=bad if field=='impulse_event_key' else [bad]
                    with self.assertRaises(RuntimeError):self.refs.decode(r)

    def test_optional_blockers_are_not_promoted_to_evidence(self):
        r={'change_event_keys':[],'assessments':[{'event_keys':[],'impulse_event_key':None,'blocking_event_keys':['V0','U999','U0']}]}
        self.assertEqual(self.refs.decode(r)['assessments'][0]['blocking_event_keys'],[self.u])
        self.assertEqual(self.refs.decode(r)['assessments'][0]['event_keys'],[])

if __name__=='__main__':unittest.main()
