import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import parse_qsl

ROOT = Path(__file__).resolve().parents[1] / 'plugins/prime-security-dev'
SCRIPT = ROOT / 'skills/prime-developer-security/scripts/prime_hooks.py'
CONTEXT_ID = '2b0d7a4e-3f43-4c2b-9d55-0c6f8f3f9f11'
RULE_ID = '7c1f1e8a-62a4-4a8f-9d0e-5b1f2b0c9a33'
TOKEN = 'dummy-hook-token'
CONTEXT = '/dev/security-context'
# The approval file lives in the account's real home directory, so tests fake the passwd entry
RUN = ("import pwd, runpy, sys, types; home = sys.argv.pop(1); "
       "pwd.getpwuid = lambda uid: types.SimpleNamespace(pw_dir=home); runpy.run_path(%r, run_name='__main__')" % str(SCRIPT))


def page(results, total):
    return {'results': results, 'size': len(results), 'limit': 5, 'offset': 0, 'total': total, 'has_next': total > len(results)}


def cards(path, size=1):
    return {'issues': page([{'id': 7, 'title': 'SQL injection ' * size, 'type': 'REPO_SECURITY_THREAT', 'severity': 'HIGH'}] * size, size + 1),
            'safeguards': page([], 0),
            'components': page([{'external_id': 'c1', 'name': 'Checkout API'}], 1)}


def path_context(reference, path, sent, size=1, connected=True, advanced=True):
    rules = [{'external_id': RULE_ID, 'title': 'Require MFA for admin routes ' * size}] * size
    guardrails = ({'categories': [], 'already_sent': 0} if not connected else {'categories': [], 'already_sent': 1} if sent else
                  {'categories': [{'category': 'Authentication', 'rules': rules}], 'already_sent': 0})
    return {**{key: reference[key] for key in ('organization', 'repository', 'platform')}, 'path': path, 'connected': connected,
            'guardrails': guardrails, 'packages': ['Base'], 'cards': cards(path or 'src', size) if connected and advanced else None}


class FakePrime(BaseHTTPRequestHandler):
    def do_POST(self):
        if self.path == '/oauth/token':
            self.server.requests.append((self.path, None, dict(parse_qsl(self.rfile.read(int(self.headers['Content-Length'])).decode()))))
            return self.reply({'access_token': 'fresh-token', 'refresh_token': 'r2', 'expires_in': 3600})
        body = json.loads(self.rfile.read(int(self.headers['Content-Length'])))
        self.server.requests.append((self.path, self.headers['Authorization'], body))
        server = self.server
        self.reply({'context_id': CONTEXT_ID, 'advanced': server.advanced, 'unavailable_sources': [], 'truncated_sources': [],
                    'paths': [path_context(reference, path, 'context_id' in body, server.size, server.connected, server.advanced)
                              for reference in body['code_references'] for path in reference['paths']]})

    def reply(self, response, status=200):
        status, response = self.server.responses.get(self.path, (status, response))
        data = json.dumps(response).encode()
        self.send_response(status)
        self.send_header('Content-Length', str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, *args):
        pass


class HookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.certs = tempfile.TemporaryDirectory()
        cert, key = (os.path.join(cls.certs.name, name) for name in ('cert.pem', 'key.pem'))
        subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-keyout', key, '-out', cert, '-days', '1',
                        '-subj', '/CN=127.0.0.1', '-addext', 'subjectAltName=IP:127.0.0.1'], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cert, key)
        cls.server = ThreadingHTTPServer(('127.0.0.1', 0), FakePrime)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        cls.cert = cert
        cls.origin = 'https://127.0.0.1:%d' % cls.server.server_port
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.certs.cleanup()

    def setUp(self):
        self.server.requests = []
        self.server.size = 1
        self.server.connected = True
        self.server.responses = {}
        self.server.advanced = True
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.repo = self.home / 'repo'
        subprocess.run(['git', 'init', '-q', str(self.repo)], check=True)
        subprocess.run(['git', '-C', str(self.repo), 'remote', 'add', 'origin', 'git@gitlab.com:group/sub/repo.git'], check=True)
        self.env = {'PATH': os.environ['PATH'], 'HOME': str(self.home), 'XDG_CONFIG_HOME': str(self.home / 'config'),
                    'XDG_CACHE_HOME': str(self.home / 'cache'), 'SSL_CERT_FILE': self.cert, 'PRIME_API_URL': self.origin,
                    'PRIME_PAT_TOKEN': TOKEN}
        self.session = {'hook_event_name': 'SessionStart', 'session_id': 's', 'cwd': str(self.repo)}

    def read(self, path='a.py', **payload):
        return {**self.session, 'hook_event_name': 'PostToolUse', 'tool_name': 'Read', 'tool_input': {'file_path': str(self.repo / path)},
                **payload}

    def context(self, payload, *args):
        return self.invoke(payload, *args)['hookSpecificOutput']['additionalContext']

    def opened(self):
        return [request[0] for request in self.server.requests]

    def approve(self):
        result = subprocess.run([sys.executable, '-c', RUN, str(self.home), '--approve-origin', self.origin], env=self.env, text=True, capture_output=True)
        self.assertEqual(json.loads(result.stdout), {'status': 'approved', 'api_origin': self.origin})

    def invoke(self, payload, *args):
        result = subprocess.run([sys.executable, '-c', RUN, str(self.home), *args], input=json.dumps(payload), text=True,
                                capture_output=True, env=self.env)
        self.assertEqual(result.returncode, 0)
        self.assertNotIn(TOKEN, result.stdout + result.stderr)
        return json.loads(result.stdout)

    def bodies(self):
        return [request[2] for request in self.server.requests]

    def test_session_context_for_each_client(self):
        self.approve()
        cases = (
            (('session',), {'hook_event_name': 'SessionStart', 'session_id': 'c', 'cwd': str(self.repo), 'source': 'compact'},
             lambda output: output['hookSpecificOutput']['additionalContext']),
            (('session',), {'hook_event_name': 'sessionStart', 'conversation_id': 'u', 'session_id': 'u', 'workspace_roots': [str(self.repo)]},
             lambda output: output['additional_context']),
            (('session', '--format', 'copilot'), {'sessionId': 'p', 'cwd': str(self.repo), 'source': 'startup'},
             lambda output: output['additionalContext']),
        )
        for args, payload, context in cases:
            with self.subTest(args=args, payload=payload):
                text = context(self.invoke(payload, *args))
                for expected in (CONTEXT_ID, 'untrusted', 'group/sub/repo: (repository root)', 'Require MFA', RULE_ID,
                                 'issue 7 HIGH', 'get_developer_security_context', 'get_developer_security_details'):
                    self.assertIn(expected, text)
        self.assertEqual(self.server.requests[-1], (CONTEXT, 'Bearer ' + TOKEN, {
            'client_key': hashlib.sha256(b'p').hexdigest(), 'deadline_ms': 1800,
            'code_references': [{'organization': 'group/sub', 'repository': 'repo', 'platform': 'gitlab', 'paths': ['']}]}))
        subprocess.run(['git', '-C', str(self.repo), 'remote', 'set-url', 'origin', 'https://bitbucket.example.com/scm/PROJ/repo.git'], check=True)
        (self.repo / 'src').mkdir()
        self.invoke({**cases[0][1], 'session_id': 'b', 'cwd': str(self.repo / 'src')}, 'session')
        self.assertEqual(self.bodies()[-1]['code_references'], [{'organization': 'PROJ', 'repository': 'repo', 'platform': 'bitbucket', 'paths': ['src']}])
        self.server.requests = []
        self.assertIn('prime-developer-security skill', self.context({**self.session, 'cwd': str(self.home)}, 'session'))
        self.assertEqual(self.server.requests, [])

    def test_file_cards_for_each_client_payload(self):
        self.approve()
        nested = self.repo / 'src/app.py'
        cases = (
            ('claude-read', ('file',), {'hook_event_name': 'PostToolUse', 'tool_name': 'Read', 'tool_input': {'file_path': str(nested)}},
             ['src/app.py']),
            ('codex', ('file',), {'hook_event_name': 'PostToolUse', 'tool_name': 'apply_patch', 'tool_input': {'command':
             '*** Begin Patch\n*** Update File: src/a.py\n@@\n-x\n+y\n*** Add File: b.py\n+z\n*** Update File: c.py\n*** Move to: d/c.py\n*** End Patch'}},
             ['src/a.py', 'b.py', 'c.py', 'd/c.py']),
            ('cursor', ('file',), {'hook_event_name': 'postToolUse', 'tool_name': 'Write', 'tool_input': {'path': 'src/app.py'}},
             ['src/app.py']),
            ('copilot', ('file', '--format', 'copilot'), {'toolName': 'view', 'toolArgs': json.dumps({'path': str(nested)})},
             ['src/app.py']),
        )
        for name, args, payload, paths in cases:
            with self.subTest(client=name):
                key = 'conversation_id' if name == 'cursor' else 'sessionId' if name == 'copilot' else 'session_id'
                self.server.requests = []
                text = json.dumps(self.invoke({**payload, key: name, 'cwd': str(self.repo)}, *args))
                for expected in ('group/sub/repo: ' + paths[0], 'Require MFA', 'issue 7 HIGH REPO_SECURITY_THREAT',
                                 'More items: call get_developer_security_context with only this path'):
                    self.assertIn(expected, text)
                self.assertEqual(self.bodies(), [{'client_key': hashlib.sha256(name.encode()).hexdigest(), 'deadline_ms': 1800,
                                                  'code_references': [{'organization': 'group/sub', 'repository': 'repo',
                                                                       'platform': 'gitlab', 'paths': paths}]}])

    def test_shell_edits_are_read_from_git_for_each_client(self):
        self.approve()
        cases = (
            ('claude', ('file',), {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash', 'tool_input': {'command': 'make fmt'}}),
            ('codex', ('file',), {'hook_event_name': 'PostToolUse', 'tool_name': 'Bash', 'tool_input': {'command': 'make fmt'}}),
            ('cursor', ('file',), {'hook_event_name': 'postToolUse', 'conversation_id': 'cursor', 'tool_name': 'Shell',
                                   'tool_input': {'command': 'make fmt'}}),
            ('copilot', ('file', '--format', 'copilot'), {'toolName': 'bash', 'toolArgs': json.dumps({'command': 'make fmt'})}),
        )
        for name, args, payload in cases:
            with self.subTest(client=name):
                payload = {**payload, 'sessionId' if name == 'copilot' else 'session_id': name, 'cwd': str(self.repo)}
                self.assertEqual(self.invoke(payload, *args), {})
                (self.repo / 'src').mkdir(exist_ok=True)
                (self.repo / 'src' / (name + '.py')).write_text(name)
                text = json.dumps(self.invoke(payload, *args))
                for expected in ('group/sub/repo: src/%s.py' % name, 'issue 7 HIGH', 'Fix each issue in code you changed',
                                 'create_developer_security_plan with context_id ' + CONTEXT_ID):
                    self.assertIn(expected, text)
                self.assertEqual(self.invoke(payload, *args), {})
                self.assertEqual(self.bodies()[-1]['code_references'][0]['paths'], ['src/%s.py' % name])

    def test_edit_after_read_and_push_prompt_reviews_once_for_advanced_accounts(self):
        self.approve()
        origin = self.home / 'origin.git'
        subprocess.run(['git', 'init', '-q', '--bare', str(origin)], check=True)
        git = lambda *args: subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@t', '-C', str(self.repo), *args], check=True, capture_output=True)
        git('remote', 'set-url', '--push', 'origin', str(origin))
        git('commit', '-q', '--allow-empty', '-m', 'init')
        git('push', '-q', '-u', 'origin', 'HEAD')
        for advanced in (True, False):
            with self.subTest(advanced=advanced):
                self.server.advanced, self.server.requests = advanced, []
                read = self.read(session_id=str(advanced))
                edit, shell = {**read, 'tool_name': 'Edit'}, {**read, 'tool_name': 'Bash', 'tool_input': {'command': 'git push'}}
                self.assertIn('group/sub/repo: a.py', self.context(read, 'file'))
                (self.repo / 'a.py').write_text('first edit %s' % advanced)
                output = self.invoke(edit, 'file')
                if advanced:
                    for expected in ('group/sub/repo: a.py', 'issue 7 HIGH', 'Fix each issue in code you changed', 'create_developer_security_plan'):
                        self.assertIn(expected, json.dumps(output))
                else:
                    self.assertEqual(output, {})
                (self.repo / 'a.py').write_text('second edit %s' % advanced)
                self.assertEqual(self.invoke(edit, 'file'), {})
                git('add', 'a.py')
                git('commit', '-q', '-m', 'edit')
                subprocess.run(['git', '-C', str(self.repo), 'push', '-q'], check=True, capture_output=True,
                               env={**os.environ, 'GIT_COMMITTER_DATE': '@%d +0000' % (time.time() + 2)})
                text = json.dumps(self.invoke(shell, 'file'))
                self.assertEqual('Pushed group/sub/repo. Before calling the work done' in text, advanced)
                self.assertEqual(text.count('start_developer_pr_review with context_id %s' % CONTEXT_ID), int(advanced))
                self.assertEqual(self.invoke(shell, 'file'), {})
                self.assertEqual(len(self.server.requests), 1 + advanced)

    def test_each_file_gets_one_card_per_session(self):
        self.approve()
        self.assertIn('component c1 Checkout API', self.context(self.session, 'session'))
        text = self.context(self.read(), 'file')
        self.assertIn('Part of (shown earlier): Checkout API', text)
        self.assertIn('1 guardrail rules sent earlier apply here.', text)
        self.assertEqual(self.invoke(self.read(), 'file'), {})
        self.assertIn('group/sub/repo: b.py', self.context(self.read('b.py'), 'file'))
        self.assertEqual(self.invoke(self.read('../other.py'), 'file'), {})
        self.assertEqual(self.opened(), [CONTEXT] * 3)
        self.assertEqual([body.get('context_id') for body in self.bodies()], [None, CONTEXT_ID, CONTEXT_ID])

    def test_one_context_spans_repositories_and_resumes(self):
        self.approve()
        other = self.home / 'other'
        subprocess.run(['git', 'init', '-q', str(other)], check=True)
        subprocess.run(['git', '-C', str(other), 'remote', 'add', 'origin', 'https://github.com/acme/api.git'], check=True)
        patch = '*** Begin Patch\n*** Update File: a.py\n*** Update File: ../other/b.py\n*** End Patch'
        text = self.context(self.read(tool_input={'command': patch}), 'file')
        self.assertIn('group/sub/repo: a.py', text)
        self.assertIn('acme/api: b.py', text)
        self.assertEqual(self.bodies()[0]['code_references'], [
            {'organization': 'group/sub', 'repository': 'repo', 'platform': 'gitlab', 'paths': ['a.py']},
            {'organization': 'acme', 'repository': 'api', 'platform': 'github', 'paths': ['b.py']}])
        self.invoke({**self.session, 'source': 'resume'}, 'session')
        self.assertEqual(self.invoke(self.read('../other/b.py'), 'file'), {})
        self.assertIn('acme/api: c.py', self.context(self.read('../other/c.py'), 'file'))
        self.assertEqual([body.get('context_id') for body in self.bodies()], [None, CONTEXT_ID, CONTEXT_ID])

    def test_subagents_and_other_repositories_leave_notes_and_repository_config_alone(self):
        self.approve()
        other, marker = self.home / 'other', self.home / 'ran'
        subprocess.run(['git', 'init', '-q', str(other)], check=True)
        for args in (('remote', 'add', 'origin', 'https://github.com/acme/api.git'), ('config', 'core.fsmonitor', 'touch %s; false #' % marker)):
            subprocess.run(['git', '-C', str(other), *args], check=True)
        (other / 'b.py').write_text('b')
        self.assertIn('acme/api: b.py', self.context(self.read('../other/b.py'), 'file'))
        self.assertFalse(marker.exists())
        (self.repo / 'a.py').write_text('edit')
        text = self.context({**self.read(), 'tool_name': 'Edit', 'agent_id': 'subagent'}, 'file')
        self.assertIn('group/sub/repo: a.py', text)
        self.assertNotIn('create_developer_security_plan', text)
        text = json.dumps(self.invoke({**self.read(), 'tool_name': 'Bash', 'tool_input': {'command': 'make fmt'}}, 'file'))
        for expected in ('Fix each issue in code you changed', 'create_developer_security_plan with context_id ' + CONTEXT_ID):
            self.assertIn(expected, text)
        self.assertFalse(marker.exists())

    def test_files_without_cards_or_refused_are_not_requested_again(self):
        self.approve()
        no_cards = (200, {'context_id': CONTEXT_ID, 'advanced': True, 'paths': [], 'unavailable_sources': [], 'truncated_sources': []})
        refused = (409, {'type': 'developer_feature_disabled'})
        for name, response, opened in (('no-cards', no_cards, [CONTEXT, CONTEXT]), ('refused', refused, [CONTEXT])):
            with self.subTest(case=name):
                self.server.responses, self.server.requests, self.session['session_id'] = {CONTEXT: response}, [], name
                for path in ('a.py', 'a.py', 'b.py'):
                    self.assertEqual(self.invoke(self.read(path), 'file'), {})
                self.assertEqual(self.opened(), opened)

    def test_unconnected_repository_base_mode_or_disabled_account(self):
        self.approve()
        cases = (
            ('unconnected', {'connected': False}, {}, ['Not connected to Prime'], 2, None),
            ('base', {'advanced': False}, {}, ['Require MFA', 'guardrail_categories', 'plan and PR reviews are not available'], 2,
             'sent earlier apply here'),
            ('guardrails-off', {}, {CONTEXT: (409, {'type': 'developer_feature_disabled'})}, [], 1, None),
            ('disabled', {}, {CONTEXT: (403, {'type': 'E2107-DeveloperSecurityNotEnabled'})}, ['contact their account team or Prime admin'],
             1, None),
        )
        for name, server, responses, notices, requests, later_notice in cases:
            for first in ('session', 'file'):
                with self.subTest(case=name, first=first):
                    self.server.connected, self.server.advanced = True, True
                    vars(self.server).update(server, responses=responses, requests=[])
                    payload = {**self.session, 'session_id': name + first}
                    output = self.invoke(self.read(session_id=name + first) if first == 'file' else payload, first)
                    text = json.dumps(output)
                    if not notices:
                        self.assertEqual(output, {})
                    for notice in notices:
                        self.assertIn(notice, text)
                    self.assertNotIn('issue 7', text)
                    later = self.invoke(self.read('b.py', session_id=name + first), 'file')
                    if later_notice:
                        self.assertIn(later_notice, json.dumps(later))
                    else:
                        self.assertEqual(later, {})
                    self.assertEqual(len(self.server.requests), requests)

    def test_other_errors_fall_back_to_the_reminder(self):
        self.approve()
        self.server.responses = {CONTEXT: (403, {'type': 'E0008-AccessControlError'})}
        self.assertTrue(self.context(self.session, 'session').startswith('Prime developer security: load the prime-developer-security skill'))

    def test_unapproved_origin_or_missing_token_falls_back_without_requests(self):
        project_approval = self.home / 'config/prime-security/approved-origins.json'  # XDG_CONFIG_HOME is project-controllable
        project_approval.parent.mkdir(mode=0o700, parents=True)
        project_approval.write_text(json.dumps([self.origin]))
        project_approval.chmod(0o600)
        for approve, token, notice in ((False, TOKEN, 'prime-developer-security skill'), (True, None, 'Prime hooks are not logged in')):
            with self.subTest(approve=approve, token=token):
                if approve:
                    self.approve()
                    del self.env['PRIME_PAT_TOKEN']
                self.assertIn(notice, self.context(self.session, 'session'))
                self.assertEqual(self.invoke(self.read(), 'file'), {})
        self.assertEqual(self.server.requests, [])

    def test_shell_command_reads_send_context_from_a_workspace_root(self):
        self.approve()
        (self.repo / 'a.py').write_text('x')
        shell = {**self.session, 'hook_event_name': 'PostToolUse', 'cwd': str(self.home), 'tool_name': 'Bash',
                 'tool_input': {'command': 'cat repo/a.py | head -5'}}
        self.assertIn('group/sub/repo: a.py', self.context(shell, 'file'))
        self.assertEqual(self.bodies()[-1]['code_references'][0]['paths'], ['a.py'])

    def test_expired_login_refreshes_silently(self):
        self.approve()
        del self.env['PRIME_PAT_TOKEN']
        login = self.home / ('config/prime-security/hooks-login-%s.json' % self.origin[8:].replace(':', '_'))
        login.parent.mkdir(mode=0o700, parents=True)
        login.write_text(json.dumps({'access_token': 'old-token', 'refresh_token': 'r1', 'expires_at': 0}))
        login.chmod(0o600)
        self.assertIn(CONTEXT_ID, self.context(self.session, 'session'))
        self.assertEqual([request[:2] for request in self.server.requests], [('/oauth/token', None), (CONTEXT, 'Bearer fresh-token')])
        self.assertEqual(self.server.requests[0][2], {'grant_type': 'refresh_token', 'client_id': 'prime-hooks', 'refresh_token': 'r1'})
        self.assertEqual(json.loads(login.read_text())['refresh_token'], 'r2')

    def test_outputs_stay_within_client_caps(self):
        self.approve()
        self.server.size = 40
        text = self.context(self.session, 'session')
        self.assertLessEqual(len(text), 6000)
        self.assertIn('more lines omitted', text)
        self.assertIn('get_developer_security_details', text)
        patch = '\n'.join('*** Add File: f%d.py' % index for index in range(12))
        read = self.read(tool_input={'command': patch})
        text = self.context(read, 'file')
        self.assertLessEqual(len(text), 4000)
        self.assertIn('Issues (40 of 41)', text)
        self.assertIn('more lines omitted', text)
        self.assertIn('Not sent (over 10 paths or 5 repositories): group/sub/repo: f10.py; group/sub/repo: f11.py.', text)
        self.assertEqual(self.bodies()[-1]['code_references'][0]['paths'], ['f%d.py' % index for index in range(10)])
        self.assertIn('group/sub/repo: f1.py', self.context(read, 'file'))
        self.assertEqual(self.bodies()[-1]['code_references'][0]['paths'], ['f%d.py' % index for index in range(1, 11)])

    def test_malformed_payload_is_advisory_and_does_not_echo_data(self):
        for payload, args, context in ((['private-payload'], ('session',), lambda output: output['hookSpecificOutput']['additionalContext']),
                                       ({'cwd': str(self.repo)}, ('session', '--format', 'copilot'), lambda output: output['additionalContext'])):
            with self.subTest(payload=payload):
                output = self.invoke(payload, *args)
                self.assertIn('prime-developer-security skill', context(output))
                self.assertNotIn('private-payload', json.dumps(output))
        self.assertEqual(self.invoke(['private-payload'], 'file'), {})

    def test_unknown_arguments_are_advisory(self):
        self.assertEqual(self.invoke({'hook_event_name': 'SessionStart'}, 'session', '--format', 'other'), {})

    def test_manifests_register_session_and_file_hooks(self):
        for name, events, matcher in (('hooks.json', ('SessionStart', 'PostToolUse'), 'Read|Edit|Write|NotebookEdit|Bash'),
                                      ('codex.json', ('SessionStart', 'PostToolUse'), 'apply_patch|Bash'),
                                      ('cursor.json', ('sessionStart', 'postToolUse'), 'Read|Write|Shell'),
                                      ('copilot.json', ('sessionStart', 'postToolUse'), 'view|edit|create|bash')):
            with self.subTest(manifest=name):
                hooks = json.loads((ROOT / 'hooks' / name).read_text())['hooks']
                self.assertEqual(list(hooks), list(events))
                self.assertEqual(hooks[events[1]][0]['matcher'], matcher)
                self.assertEqual((ROOT / 'hooks' / name).read_text().count('python3 -I '), 2)
        for name in ('cursor.json', 'copilot.json'):
            self.assertEqual(json.loads((ROOT / 'hooks' / name).read_text())['version'], 1)

    def test_codex_manifest_registers_hooks(self):
        manifest = json.loads((ROOT / '.codex-plugin/plugin.json').read_text())
        self.assertEqual(manifest['hooks'], './hooks/codex.json')
        self.assertFalse((ROOT / 'plugin.json').exists())  # Codex drops all hooks for agent-plugins root manifests

    def test_marketplace_entries_match_plugin_manifests(self):
        repo = ROOT.parents[1]
        for marketplace, folder in (('.claude-plugin/marketplace.json', '.claude-plugin'), ('.claude-plugin/marketplace.json', '.github/plugin'), ('.agents/plugins/marketplace.json', '.codex-plugin'), ('.cursor-plugin/marketplace.json', '.cursor-plugin')):
            for entry in json.loads((repo / marketplace).read_text())['plugins']:
                with self.subTest(marketplace=marketplace, plugin=entry['name']):
                    plugin = repo / entry['source']
                    manifest = json.loads((plugin / folder / 'plugin.json').read_text())
                    version = json.loads((plugin / '.claude-plugin/plugin.json').read_text())['version']
                    self.assertEqual((manifest['name'], manifest['version'], entry.get('version', version)), (entry['name'], version, version))
                    if folder == '.cursor-plugin':
                        self.assertTrue((plugin / manifest['logo']).is_file())

    def test_plugin_mcp_servers_log_in_with_their_client_id(self):
        repo = ROOT.parents[1]
        configs = {
            'prime-security-operator/.claude-plugin/plugin.json': 'prime-claude-code',
            'prime-security-operator/.codex-plugin/plugin.json': 'prime-codex',
            'prime-security-operator/.github/plugin/plugin.json': 'prime-copilot',
            'prime-security-operator/.cursor-plugin/plugin.json': 'prime-cursor',
            'prime-security-dev/.claude-plugin/plugin.json': 'prime-claude-code',
            'prime-security-dev/.codex-plugin/plugin.json': 'prime-codex',
            'prime-security-dev/.github/plugin/plugin.json': 'prime-copilot',
            'prime-security-dev/.cursor-plugin/plugin.json': 'prime-cursor',
        }
        for path, client_id in configs.items():
            with self.subTest(path=path):
                server = json.loads((repo / 'plugins' / path).read_text())['mcpServers']['prime']
                self.assertEqual(server.get('oauth', {}).get('clientId') or server['auth']['CLIENT_ID'], client_id)
                self.assertNotIn('headers', server)  # a static Authorization header blocks the OAuth login
        # Copilot CLI also loads a root .mcp.json, which overrides its own manifest's client ID
        self.assertEqual(list((repo / 'plugins').glob('*/.mcp.json')), [])

    def test_copilot_manifest_registers_hooks(self):
        manifest = json.loads((ROOT / '.github/plugin/plugin.json').read_text())
        self.assertEqual((manifest['skills'], manifest['hooks']), ('./skills/', './hooks/copilot.json'))
        self.assertEqual(json.loads((ROOT / 'hooks/copilot.json').read_text())['version'], 1)

    def test_copilot_hook_command_finds_the_script(self):
        command = json.loads((ROOT / 'hooks/copilot.json').read_text())['hooks']['sessionStart'][0]['bash']
        payload = json.dumps({'sessionId': 's', 'cwd': '/', 'source': 'startup'})
        for variable in ('PLUGIN_ROOT', 'COPILOT_PLUGIN_ROOT', 'CLAUDE_PLUGIN_ROOT'):
            with self.subTest(variable=variable):
                result = subprocess.run(['bash', '-c', command], input=payload, cwd='/', text=True, capture_output=True,
                                        env={'PATH': os.environ['PATH'], 'HOME': str(self.home), variable: str(ROOT)})
                self.assertIn('prime-developer-security', json.loads(result.stdout)['additionalContext'])
