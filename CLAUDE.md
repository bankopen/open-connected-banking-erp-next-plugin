# CLAUDE.md
> AI instruction file. Read this before touching any code.

## Security — enforced on every commit
- Credentials: passwords, API keys, client secrets, tokens, Basic Auth headers, bearer tokens, private keys, JWT tokens (eyJ...), hardcoded connection strings
- Certificates: PEM blocks, .crt/.pem/.key/.cer/.p12/.pfx embedded in code
- PII: real email addresses (outside package metadata), real Indian mobile numbers (10-digit), real names outside test fixtures, Aadhaar/PAN numbers, GST registration numbers
- No exceptions for file type

## Env Files
- Never commit real .env files
- Placeholders only in sample files
- Credentials in environment variables or secrets manager — never in source
