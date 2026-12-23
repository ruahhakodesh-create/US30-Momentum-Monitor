import unittest
from monitor import api_billing as b

SOL='gpt-6.2-sol'
LUNA='gpt-6-luna'


class BillingMathTests(unittest.TestCase):
    def test_exact_reserve_from_measured_analysis(self):
        # Prior byte reservation was $0.69042, actual 89,569 input tokens.
        self.assertEqual(b.reserve(SOL,89569,10000),.32893)
        self.assertLess(b.reserve(SOL,89569,10000),.602503)
        self.assertGreater(b.reserve(SOL,89569,10000),.259662)

    def test_hourly_uncached_reserve(self):
        self.assertEqual(b.reserve(SOL,208601,12000,uncached=True),.54221)
        self.assertEqual(b.settled_cost(SOL,{'input_tokens':208601,'output_tokens':6000},uncached=True),.477202)
        self.assertLess(b.reserve(SOL,208601,12000,uncached=True),.558638)

    def test_actual_recorded_cache_write(self):
        usage={'input_tokens':89569,'output_tokens':7662,'input_tokens_details':{'cached_tokens':0,'cache_write_tokens':80426,'cache_write_tokens_details':{'ttl_12h_tokens':0,'ttl_30m_tokens':80426}}}
        self.assertEqual(b.settled_cost(SOL,usage),.295971)

    def test_cached_reads_and_write_ttls(self):
        usage={'input_tokens':10000,'output_tokens':2000,'input_tokens_details':{'cached_tokens':4000,'cache_write_tokens':3000,'cache_write_tokens_details':{'ttl_12h_tokens':1000,'ttl_30m_tokens':2000}}}
        self.assertEqual(b.settled_cost(SOL,usage),.0364)
        self.assertEqual(b.settled_cost(LUNA,usage,2),.02184)

    def test_long_context_prices_apply_to_whole_call(self):
        self.assertEqual(b.reserve(SOL,272000,1000),.695)
        self.assertEqual(b.reserve(SOL,272001,1000),1.38001)

    def test_incomplete_or_malformed_usage_is_not_undercharged(self):
        self.assertIsNone(b.settled_cost(SOL,{'input_tokens':123}))
        self.assertEqual(b.settled_cost(SOL,{'input_tokens':10000,'output_tokens':1000}),.035)
        self.assertEqual(b.settled_cost(SOL,{'input_tokens':10000,'output_tokens':1000,'input_tokens_details':{'cached_tokens':20000,'cache_write_tokens':0}}),.035)


class BillingIntegrationTests(unittest.TestCase):
    def test_count_exact_prompt_and_reserve_before_generation(self):
        from monitor import api_monitor as m
        from unittest.mock import patch, Mock
        count=Mock(ok=True);count.json.return_value={'object':'response.input_tokens','input_tokens':89569}
        result=Mock(ok=True);result.json.return_value={'status':'completed','usage':{'input_tokens':89569,'output_tokens':7662,'input_tokens_details':{'cached_tokens':0,'cache_write_tokens':80426}},'output':[{'type':'message','content':[{'type':'output_text','text':'{"ok":true}'}]}]}
        db=Mock();events=[]
        def request(url,**kw):
            events.append(url);return count if url.endswith('/input_tokens') else result
        def sql(method,path,**kw):
            events.append(path);return 'res-1' if method=='POST' else None
        db.call.side_effect=sql
        with patch.object(m.analysis_window,'is_open',return_value=True),patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic'}),patch.object(m.requests,'post',side_effect=request) as post,patch.object(m,'MACRO_RESERVE',0):
            output,_=m.api_request(db,SOL,'analysis','test',{'fundamentals':{'example':1}},10000)
        a,g=[x.kwargs['json'] for x in post.call_args_list]
        self.assertEqual(a,{k:g[k] for k in ('model','instructions','input','reasoning','text')})
        self.assertEqual(events[:3],['https://api.openai.com/v1/responses/input_tokens','rpc/monitor_reserve_api','https://api.openai.com/v1/responses'])
        self.assertEqual(db.call.call_args_list[0].kwargs['json']['p_reserve'],.32893)
        self.assertEqual(db.call.call_args.kwargs['json']['cost_usd'],.295971)
        self.assertEqual(db.call.call_args.kwargs['json']['usage']['input_count_method'],'provider_exact')
        self.assertTrue(output['ok'])

    def test_small_triage_uses_exact_count_at_real_remaining_stage_budget(self):
        # Production: $0.008287 discovery budget remained, but a small
        # packet's previous byte reservation was $0.00933. No cap increase.
        from monitor import api_monitor as m
        from unittest.mock import patch, Mock
        available=.008287
        count=Mock(ok=True);count.json.return_value={"object":"response.input_tokens","input_tokens":7106}
        result=Mock(ok=True);result.json.return_value={"status":"completed","usage":{"input_tokens":7106,"output_tokens":319},"output":[{"type":"message","content":[{"type":"output_text","text":"{\"items\":[]}"}]}]}
        db=Mock()
        def reserve(method,path,**kw):
            if method=="POST":return "reserved" if kw["json"]["p_reserve"]<=available else None
            return None
        db.call.side_effect=reserve
        with patch.object(m.analysis_window,"is_open",return_value=True),patch.dict("os.environ",{"OPENAI_API_KEY":"synthetic"}),patch.object(m.requests,"post",side_effect=[count,result]) as post,patch.object(m,"MACRO_RESERVE",0):
            value,_=m.api_request(db,m.LUNA,"triage","test",{"items":[[0,"synthetic headline"]],"confirmed":"x"*24000},1800)
        self.assertEqual(value,{"items":[]})
        self.assertEqual(post.call_count,2)
        self.assertTrue(post.call_args_list[0].args[0].endswith("/input_tokens"))
        self.assertLess(db.call.call_args_list[0].kwargs["json"]["p_reserve"],available)
        self.assertEqual(db.call.call_args.kwargs["json"]["usage"]["input_count_method"],"provider_exact")

    def test_insufficient_budget_never_calls_generation(self):
        from monitor import api_monitor as m
        from unittest.mock import patch, Mock
        count=Mock(ok=True);count.json.return_value={'object':'response.input_tokens','input_tokens':89569}
        db=Mock();db.call.return_value=None
        with patch.object(m.analysis_window,'is_open',return_value=True),patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic'}),patch.object(m.requests,'post',return_value=count) as post,patch.object(m,'MACRO_RESERVE',0):
            with self.assertRaisesRegex(RuntimeError,'API budget exhausted'):m.api_request(db,SOL,'analysis','test',{},10000)
        self.assertEqual(post.call_count,1)
        self.assertTrue(post.call_args.args[0].endswith('/input_tokens'))

    def test_invalid_count_falls_back_to_conservative_reserve(self):
        from monitor import api_monitor as m
        from unittest.mock import patch, Mock
        res=Mock(ok=True);res.json.return_value={'object':'response.input_tokens','input_tokens':True}
        db=Mock();db.call.return_value=None
        with patch.object(m.analysis_window,'is_open',return_value=True),patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic'}),patch.object(m.requests,'post',return_value=res) as post,patch.object(m,'MACRO_RESERVE',0):
            with self.assertRaisesRegex(RuntimeError,'API budget exhausted'):m.api_request(db,SOL,'analysis','test',{'large':'x'*100000},10000)
        self.assertEqual(post.call_count,1)
        self.assertGreater(db.call.call_args.kwargs['json']['p_reserve'],.35)

    def test_local_count_bound_uses_conservative_verified_estimate(self):
        from monitor import api_monitor as m
        from unittest.mock import patch, Mock
        res=Mock(ok=False,status_code=400);res.json.return_value={"error":{"param":"input"}}
        db=Mock();db.call.return_value=None;db.get.return_value=[]
        with patch.object(m.analysis_window,'is_open',return_value=True),patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic'}),patch.object(m.requests,'post',return_value=res),patch.object(m,'MACRO_RESERVE',0),patch.object(m.token_budget,'local_input_bound',return_value=93569):
            with self.assertRaisesRegex(RuntimeError,'API budget exhausted'):m.api_request(db,SOL,'analysis','test',{'large':'x'*300000},10000)
        self.assertEqual(db.call.call_args.kwargs['json']['p_reserve'],b.reserve(SOL,93569,10000))

    def test_guard_disables_local_estimate_after_underestimate(self):
        from monitor import api_monitor as m
        from unittest.mock import patch, Mock
        res=Mock(ok=False,status_code=400);res.json.return_value={"error":{"param":"input"}}
        gen=Mock(ok=True);gen.json.return_value={'status':'completed','usage':{'input_tokens':95000,'output_tokens':10},'output':[{'type':'message','content':[{'type':'output_text','text':'{"ok":true}'}]}]}
        db=Mock();db.call.return_value='res-1';db.get.return_value=[]
        with patch.object(m.analysis_window,'is_open',return_value=True),patch.dict('os.environ',{'OPENAI_API_KEY':'synthetic'}),patch.object(m.requests,'post',side_effect=[res,gen]),patch.object(m,'MACRO_RESERVE',0),patch.object(m.token_budget,'local_input_bound',return_value=93569),patch.object(m,'set_control') as save:
            m.api_request(db,SOL,'analysis','test',{'large':'x'*300000},10000)
        self.assertTrue(save.call_args.args[2]['local_disabled'])
        self.assertEqual(save.call_args.args[2]['actual_input_tokens'],95000)

if __name__=='__main__':unittest.main()
