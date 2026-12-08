// Pi extension (@earendil-works/pi-coding-agent). Loaded from the repository's root package.json.
const reminder = 'Prime developer security: load the prime-developer-security skill before your first code edit. Plan ready: offer a Prime plan review before coding. Prime issues in code you change: fix them; ask about others before pushing. Pull request pushed: offer a Prime PR review.';

export default function primeSecurityDev(pi) {
  // Runs before each agent run. Pi patches only changed sections, so an unchanged reminder keeps
  // the prompt cache, and the section is rebuilt after compaction. Skip it when the skill is
  // disabled (for example `--no-skills`) so the model is never pointed at a missing skill.
  pi.on('before_agent_start', (event) => {
    const options = event.systemPromptOptions;
    if (options.skills.some((skill) => skill.name === 'prime-developer-security')) {
      options.sections.prime_developer_security = reminder;
    } else {
      delete options.sections.prime_developer_security;
    }
  });
}
