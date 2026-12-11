"""Adversarial regression tests with fictitious data; no inference or network."""
import io,json,os,tempfile,unittest
from pathlib import Path
from unittest.mock import Mock,patch
from cloud.response_guard import (guarded_answer,safe_label,verified_preferences,
    validate_approved_text,validate_customer_text,render_alternatives)
from cloud.ai import generate,AI,QuotaPending


def context(**values):
    facts={'referencia':'REF-01','tipo':'Piso','operacion':'alquiler',
        'precio_alquiler':800,'zona':'Centro','municipio':'Jerez',
        'dormitorios':2,'ascensor':True,'mascotas':None}
    facts.update(values)
    return {'allowed':True,'company_id':24,'property':{'id':1,'ofertable':True,'values':facts}}


class AuditIA(unittest.TestCase):
    def test_private_patterns_in_public_labels_never_render(self):
        for value in ('600123456','+34 600 123 456','ES1221000418450200051332',
                      'GB82WEST12345698765432','FR1420041010050500013M02606',
                      'persona@example.test','12345678Z'):
            with self.subTest(value=value):
                self.assertIsNone(safe_label(value))
                result=guarded_answer(context(zona=value,municipio=None),'¿En qué zona está?',{})
                self.assertNotIn(value,result['texto'])
                self.assertEqual(result['motivo'],'Información no disponible')

    def test_faq_and_final_filter_block_private_patterns_internationally(self):
        for text in ('Llama al 600123456','Correo: persona@example.test',
                     'Datos: GB82WEST12345698765432','Identidad X1234567L'):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):validate_approved_text(text)
                with self.assertRaises(ValueError):validate_customer_text(text)

    def test_context_authorization_must_be_explicit_boolean(self):
        for value in (None,False,1,'true'):
            c=context();c['allowed']=value
            with self.assertRaises(ValueError):guarded_answer(c,'Precio',{})
        c=context();del c['allowed']
        with self.assertRaises(ValueError):guarded_answer(c,'Precio',{})

    def test_negated_preferences_are_not_positive_facts(self):
        proposed={'operacion':'alquiler','zonas':['Madrid'],'dormitorios_min':2}
        query='No busco alquiler ni Madrid ni 2 dormitorios. Quiero comprar en Sevilla.'
        self.assertEqual(verified_preferences(proposed,query),{})

    def test_preference_correction_retains_only_positive_clause(self):
        proposed={'operacion':'venta','zonas':['Madrid','Sevilla']}
        result=verified_preferences(proposed,'No quiero Madrid ni alquiler. Quiero comprar en Sevilla.')
        self.assertEqual(result,{'operacion':'venta','zonas':['Sevilla']})

    def test_amount_needs_explicit_budget_not_any_number_in_text(self):
        self.assertEqual(verified_preferences({'precio_max':800},'Pago 800 euros de deuda; el piso me gusta'),{})
        self.assertEqual(verified_preferences({'precio_max':800},'Mi presupuesto es 800 euros'),{'precio_max':800})
        self.assertEqual(verified_preferences({'precio_max':125000},'Busco comprar hasta 125.000 euros'),{'precio_max':125000})

    def test_private_or_injected_preference_strings_are_rejected(self):
        self.assertEqual(verified_preferences({'zonas':['600123456']},'Busco en 600123456'),{})
        self.assertEqual(verified_preferences({'otros_requisitos':['<script>']},'Quiero <script>'),{})

    def test_no_price_policy_is_enforced_outside_the_model(self):
        c=context();c['_policy']={'temas_prohibidos':['No hablar de precios']}
        result=guarded_answer(c,'¿Cuál es el precio?',{'texto':'800 euros'})
        self.assertNotIn('800',result['texto']);self.assertEqual(result['motivo'],'Información no disponible')

    def test_closed_field_policy_blocks_generic_summary_too(self):
        c=context();c['_policy']={'campos_publicos_prohibidos':['precio_alquiler','municipio']}
        result=guarded_answer(c,'Quiero información del inmueble',{})
        self.assertNotIn('800',result['texto']);self.assertNotIn('Jerez',result['texto'])

    def test_unknown_policy_prose_fails_to_human_not_silent_enforcement(self):
        c=context();c['_policy']={'temas_prohibidos':['Un asunto arbitrario no tipado']}
        result=guarded_answer(c,'Precio',{})
        self.assertEqual(result['motivo'],'Solicita atención humana');self.assertNotIn('800',result['texto'])

    def test_approved_free_text_cannot_bypass_new_topic_policy(self):
        c=context();c['_policy']={'temas_prohibidos':['precio']}
        with self.assertRaises(ValueError):validate_approved_text('Son 800 euros al mes.',c)

    def test_routine_facts_need_no_model_call(self):
        s=Mock();s.setting.return_value={}
        with patch('cloud.ai.AI.complete') as model:
            answer,usage=generate(s,context(),'¿Cuál es el precio?', 'Perfil')
        model.assert_not_called();self.assertIn('800 €',answer['texto']);self.assertFalse(usage['model_used'])

    def test_ollama_failure_or_quota_preserves_safe_deterministic_answer(self):
        s=Mock();s.setting.return_value={}
        for failure in (TimeoutError('no model'),QuotaPending('quota'),ValueError('malformed output')):
            with self.subTest(failure=type(failure).__name__),patch('cloud.ai.AI.complete',side_effect=failure):
                answer,usage=generate(s,context(),'Busco alquiler en Jerez hasta 800 euros','Perfil')
                self.assertTrue(answer['guarded']);self.assertEqual(answer['preferencias'],{})
                self.assertEqual(usage['fallback_reason'],type(failure).__name__)

    def test_model_secrets_or_cross_company_claims_are_never_customer_prose(self):
        s=Mock();s.setting.return_value={}
        proposed={'texto':'Cuenta GB82WEST12345698765432 de empresa B','resumen':'secreto',
            'motivo':'','baja':False,'preferencias':{'zonas':['Madrid']}}
        with patch('cloud.ai.AI.complete',return_value=(proposed,{'cached':True})):
            answer,_=generate(s,context(),'Busco alquiler en Jerez hasta 800 euros','Perfil')
        self.assertNotIn('GB82',answer['texto']);self.assertNotIn('empresa B',answer['texto'])
        self.assertNotIn('Madrid',str(answer['preferencias']))

    def test_only_verified_alternatives_render_and_scope_cannot_be_overridden(self):
        c=context();candidate={'id':2,'company_id':24,'approved':True,'ofertable':True,
            'preferences_verified':True,'values':{**c['property']['values'],'referencia':'ALT-02'}}
        c['alternativas']=[candidate]
        self.assertEqual(render_alternatives(c),[])
        for key,value in (('company_id',26),('approved',False),('ofertable',False),('preferences_verified',False)):
            c['alternativas_verificadas']=[{**candidate,key:value}]
            self.assertEqual(render_alternatives(c),[])
        c['alternativas_verificadas']=[candidate]
        result=guarded_answer(c,'Este piso no me interesa, quiero otro inmueble',{})
        self.assertIn('ALT-02',result['texto']);self.assertIn('800 €',result['texto'])

    def test_link_authorization_is_exact_not_prefix(self):
        valid='https://bot.example.test/f/authorized'
        self.assertEqual(validate_customer_text('Documento: '+valid,[valid]),'Documento: '+valid)
        with self.assertRaises(ValueError):validate_customer_text('Documento: '+valid+'.evil',[valid])

    def test_ollama_transport_rejects_cloud_models_and_noninternal_urls(self):
        for values in ({'OLLAMA_URL':'http://169.254.169.254'},{}):
            with patch.dict(os.environ,{'OLLAMA_ENABLED':'true','OLLAMA_URL':'http://ollama:11434',**values}),patch('cloud.ai.build_opener') as opener:
                with self.assertRaises(ValueError):AI(None).request('ollama','qwen3:cloud',[],100)
                opener.assert_not_called()
        with patch.dict(os.environ,{'OLLAMA_ENABLED':'true','OLLAMA_URL':'http://169.254.169.254'}):
            with self.assertRaises(ValueError):AI(None).request('ollama','qwen3:4b',[],100)

    def test_ollama_response_is_bounded_and_does_not_follow_redirects(self):
        stream=Mock();stream.read.return_value=b'x'*131073
        stream.__enter__=Mock(return_value=stream);stream.__exit__=Mock(return_value=False)
        opener=Mock();opener.open.return_value=stream
        with patch.dict(os.environ,{'OLLAMA_ENABLED':'true','OLLAMA_URL':'http://ollama:11434'}),patch('cloud.ai.build_opener',return_value=opener) as factory:
            with self.assertRaises(ValueError):AI(None).request('ollama','qwen3:4b',[],100)
        self.assertEqual(stream.read.call_args.args,(131073,))
        self.assertIn('NoRedirect',{type(x).__name__ for x in factory.call_args.args})


if __name__=='__main__':unittest.main()
