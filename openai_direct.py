"""Appel direct de l'API OpenAI (Chat Completions) pour les modèles GPT-6, sans passer par llama-index.

Pourquoi : gpt-4.1, gpt-4.1-mini et gpt-4o-mini sont arrêtés par OpenAI le 14 janvier 2027 ; le remplaçant
désigné est gpt-6-luna (décision de Thierry, 25/12/2026 : « partons sur Luna »). Les modèles GPT-6 ont un
réglage de réflexion (« reasoning_effort ») ; il est mis à « none » pour garder le coût et le délai d'un
modèle sans réflexion, comme gpt-4.1. Même interface que AlbertLLM : .model, .temperature, .complete(prompt)
qui renvoie un objet .text / .raw['usage'] lu par les traces. Aucune clé dans les erreurs."""
import json
import re
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

URL = 'https://api.openai.com/v1/chat/completions'
MODELE_PRINCIPAL = 'gpt-6-luna'
MODELE_SECOURS = 'gpt-6.1-terra'
# Essai admin seulement (25/12/2026) : Sol n'accepte pas « none », réflexion minimale « low ».
MODELE_SOL = 'gpt-6.2-sol'


def luna_low(api_key, *, max_tokens=3000, timeout=60):
    """Essai admin (29/12/2026) : Luna avec une réflexion courte, pour comparer avec Luna sans réflexion et Sol."""
    return OpenAIDirect(MODELE_PRINCIPAL, api_key, max_tokens=max_tokens, timeout=timeout, reasoning_effort='low')


def luna(api_key, *, max_tokens=900, timeout=40):
    """Essai admin : Luna sans réflexion (moteur des collègues du 25 au 29/12/2026), pour comparer."""
    return OpenAIDirect(MODELE_PRINCIPAL, api_key, max_tokens=max_tokens, timeout=timeout)


ESSAIS = {'sol': lambda key: sol(key), 'luna_low': lambda key: luna_low(key), 'luna': lambda key: luna(key)}


def essai(moteur, api_key):
    """Moteur d'essai d'un lot admin (sans secours), ou None hors essai."""
    fabrique = ESSAIS.get(moteur)
    return fabrique(api_key) if fabrique else None


def sol(api_key, *, max_tokens=4000, timeout=90):
    """La sortie maximale inclut les jetons de réflexion : marge large pour ne pas tronquer."""
    return OpenAIDirect(MODELE_SOL, api_key, max_tokens=max_tokens, timeout=timeout, reasoning_effort='low')


class OpenAIDirectError(RuntimeError):
    pass


class OpenAIDirect:
    def __init__(self, model, api_key, *, max_tokens=900, timeout=40, reasoning_effort='none', temperature=0.0):
        if not isinstance(model, str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,100}', model):
            raise OpenAIDirectError('Identifiant de modèle OpenAI non conforme.')
        self._api_key = api_key
        self.provider = 'openai'
        self.model = model
        self.temperature = temperature
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.reasoning_effort = reasoning_effort
        self.resolved_model = None
        self._sans_temperature = False

    def _payload(self, prompt):
        payload = {'model': self.model, 'messages': [{'role': 'user', 'content': str(prompt)}],
                   'max_completion_tokens': self.max_tokens}
        if self.reasoning_effort:
            payload['reasoning_effort'] = self.reasoning_effort
        if not self._sans_temperature and self.temperature is not None:
            payload['temperature'] = self.temperature
        return payload

    def _post(self, payload):
        if not isinstance(self._api_key, str) or not self._api_key.strip():
            raise OpenAIDirectError('Clé OpenAI absente des secrets.')
        request = Request(URL, method='POST', data=json.dumps(payload).encode(),
                          headers={'Authorization': 'Bearer ' + self._api_key.strip(),
                                   'Content-Type': 'application/json'})
        with urlopen(request, timeout=self.timeout) as response:
            return json.loads(response.read())

    def complete(self, prompt, **kwargs):
        if kwargs:
            raise OpenAIDirectError('Paramètres supplémentaires non pris en charge.')
        try:
            try:
                data = self._post(self._payload(prompt))
            except HTTPError as exc:
                detail = exc.read().decode('utf-8', 'replace')[:500] if exc.fp else ''
                exc.close()
                # Si le modèle refuse la température (réglage fixe), un seul nouvel essai sans elle.
                if exc.code == 400 and 'temperature' in detail and not self._sans_temperature:
                    self._sans_temperature = True
                    data = self._post(self._payload(prompt))
                else:
                    raise OpenAIDirectError(f'OpenAI a refusé l’appel ({exc.code}).') from None
        except HTTPError as exc:
            exc.close()
            raise OpenAIDirectError(f'OpenAI a refusé l’appel ({exc.code}).') from None
        except (URLError, TimeoutError, OSError):
            raise OpenAIDirectError('Connexion OpenAI indisponible ou délai dépassé.') from None
        except ValueError:
            raise OpenAIDirectError('Réponse OpenAI illisible.') from None
        try:
            choice = data['choices'][0]
            content = choice['message']['content']
        except (KeyError, IndexError, TypeError):
            raise OpenAIDirectError('Réponse OpenAI non conforme.') from None
        if choice.get('finish_reason') == 'length':
            raise OpenAIDirectError('Réponse OpenAI tronquée par la limite de sortie.')
        if not isinstance(content, str) or not content.strip():
            raise OpenAIDirectError('OpenAI ne fournit pas de réponse textuelle.')
        self.resolved_model = data.get('model') if isinstance(data.get('model'), str) else self.model
        return SimpleNamespace(text=content, raw={'usage': data.get('usage')})


ARRET_GPT41 = '2027-01-14'


# Moteur des collègues depuis le 29/12/2026 (décision de Thierry, « place Sol » : le plus efficace au rejeu).
MODELE_COLLEGUES = MODELE_SOL
MARGE_REFLEXION = 3000


def modele(api_key, *, max_tokens=900, timeout=40, secours=True, aujourd_hui=None):
    """Sol avec réflexion « low » (la plus basse que Sol accepte). La sortie maximale compte aussi les jetons de
    réflexion : marge ajoutée pour ne pas tronquer. Secours seulement si l'appel à Sol échoue (panne, délai,
    quota) : Luna sans réflexion, puis Terra ; la trace l'indique (secours utilisé)."""
    from albert_adapter import ModeleAvecSecours
    principal = OpenAIDirect(MODELE_COLLEGUES, api_key, max_tokens=max_tokens + MARGE_REFLEXION,
                             timeout=max(timeout, 60), reasoning_effort='low')
    if not secours:
        return principal
    filet = ModeleAvecSecours(OpenAIDirect(MODELE_PRINCIPAL, api_key, max_tokens=max_tokens, timeout=timeout),
                              OpenAIDirect(MODELE_SECOURS, api_key, max_tokens=max_tokens, timeout=timeout))
    return ModeleAvecSecours(principal, filet)
