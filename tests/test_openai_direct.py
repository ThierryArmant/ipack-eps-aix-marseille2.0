import unittest
from unittest import mock
import io
from urllib.error import HTTPError

import openai_direct as od


def reponse(texte='Réponse', modele='gpt-6-luna-2026-09-22'):
    return {'model': modele, 'choices': [{'message': {'content': texte}, 'finish_reason': 'stop'}],
            'usage': {'prompt_tokens': 100, 'completion_tokens': 20, 'total_tokens': 120}}


class OpenAIDirectTests(unittest.TestCase):
    def test_luna_sans_reflexion_et_compteurs(self):
        llm = od.OpenAIDirect('gpt-6-luna', 'cle')
        with mock.patch.object(llm, '_post', return_value=reponse()) as post:
            r = llm.complete('Question')
        envoye = post.call_args[0][0]
        self.assertEqual(envoye['model'], 'gpt-6-luna')
        self.assertEqual(envoye['reasoning_effort'], 'none')
        self.assertEqual(envoye['max_completion_tokens'], 900)
        self.assertEqual(r.text, 'Réponse')
        self.assertEqual(r.raw['usage']['prompt_tokens'], 100)
        from documentary_review import response_token_usage
        self.assertEqual(response_token_usage(r)['output_tokens'], 20)

    def test_temperature_refusee_un_seul_nouvel_essai(self):
        llm = od.OpenAIDirect('gpt-6-luna', 'cle')
        refus = HTTPError(od.URL, 400, 'bad', {}, io.BytesIO(b'{"error":{"message":"Unsupported parameter: temperature"}}'))
        with mock.patch.object(llm, '_post', side_effect=[refus, reponse()]) as post:
            self.assertEqual(llm.complete('Q').text, 'Réponse')
        self.assertIn('temperature', post.call_args_list[0][0][0])
        self.assertNotIn('temperature', post.call_args_list[1][0][0])

    def test_reponse_tronquee_refusee(self):
        llm = od.OpenAIDirect('gpt-6-luna', 'cle')
        r = reponse(); r['choices'][0]['finish_reason'] = 'length'
        with mock.patch.object(llm, '_post', return_value=r):
            with self.assertRaises(od.OpenAIDirectError):
                llm.complete('Q')

    def test_collegues_sur_sol_reflexion_low_avec_marge(self):
        m = od.modele('cle', max_tokens=600, timeout=30)
        self.assertEqual((m.primary.model, m.primary.reasoning_effort, m.primary.max_tokens, m.primary.timeout),
                         ('gpt-6.2-sol', 'low', 3600, 60))
        seul = od.modele('cle', max_tokens=900, timeout=45, secours=False)
        self.assertEqual((seul.model, seul.max_tokens), ('gpt-6.2-sol', 3900))

    def test_secours_luna_puis_terra_si_sol_echoue(self):
        m = od.modele('cle')
        self.assertEqual((m.fallback.primary.model, m.fallback.primary.reasoning_effort), ('gpt-6-luna', 'none'))
        self.assertEqual(m.fallback.fallback.model, 'gpt-6.1-terra')
        with mock.patch.object(m.primary, '_post', side_effect=OSError('réseau')), \
             mock.patch.object(m.fallback.primary, '_post', return_value=reponse()):
            self.assertEqual(m.complete('Q').text, 'Réponse')
        self.assertEqual(m.resolved_model, 'gpt-6-luna-2026-09-22')
        self.assertNotIn('gpt-4.1', repr(vars(m.fallback.fallback)))

    def test_plus_aucun_modele_arrete_dans_le_moteur_des_collegues(self):
        app = open('app.py', encoding='utf-8').read()
        self.assertNotIn("OpenAI(model='gpt-4.1'", app)
        self.assertNotIn("OpenAI(model='gpt-4o-mini', temperature=0.0, api_key=openai_api_key,\n                                     max_tokens=900", app)
        self.assertIn('openai_direct.modele(openai_api_key, max_tokens=600, timeout=30)', app)


if __name__ == '__main__':
    unittest.main()


class EssaiSolAdmin(unittest.TestCase):
    def test_sol_reflexion_low_et_marge_de_sortie(self):
        s = od.sol('cle')
        self.assertEqual((s.model, s.reasoning_effort, s.max_tokens), ('gpt-6.2-sol', 'low', 4000))

    def test_sol_seulement_dans_le_lot_admin(self):
        import admin_retest_113_live as a
        self.assertIn('sol', a.ENGINE_CHOICES.values())
        app = open('app.py', encoding='utf-8').read()
        self.assertIn('if _gpt41_selection and _lot_moteur in getattr(openai_direct, "ESSAIS", {}):', app)
        self.assertEqual(app.count('openai_direct.essai(_lot_moteur, openai_api_key)'), 2)
        self.assertIn('luna_low', a.ENGINE_CHOICES.values())

    def test_luna_low(self):
        m = od.essai('luna_low', 'cle')
        self.assertEqual((m.model, m.reasoning_effort), ('gpt-6-luna', 'low'))
        self.assertEqual(od.essai('sol', 'cle').model, 'gpt-6.2-sol')
        self.assertIsNone(od.essai('gpt41_tout', 'cle'))
