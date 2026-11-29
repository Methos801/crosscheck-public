# Support and usage questions

CrossCheck is an advisory pilot and public engineering demonstrator. Public source availability does not establish a support service, response-time guarantee, sponsorship program, or production warranty.

Use the [public issue tracker](https://github.com/Methos801/crosscheck-public/issues) for reproducible bugs and narrowly described feature requests. Use a discussion category only if the maintainer actually enables one. For suspected vulnerabilities, follow [Security](SECURITY.md) and keep sensitive details out of public issues.

For a bug report, include the core version, adapter version, host version, operating system, reproduction steps, and a sanitized expected-versus-observed result. Explain whether the behavior came from the Python CLI, an MCP request, a host hook, a Cowork skill, or the static demonstration. Those are distinct execution paths.

Before sharing an error record, remove credentials, source from private repositories, personal paths, internal hostnames, document text, and unrelated environment values. A complete raw `.crosscheck` directory should remain private unless a maintainer specifically explains which sanitized item is needed.

For model quality reports, include the model identifier, quantization where applicable, context limit, generation settings, packet size, and the adjudicated finding. Explain whether the quote was authentic and whether the reasoning was correct. One impressive example or one failure should not be presented as a general benchmark.

Configuration and adapter support are bounded by the published compatibility matrix. A documented API or an existing adapter is not proof that the exact host version has been qualified. Contributions with repeatable native-host evidence are welcome.
