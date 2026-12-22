# Putting AgencyBD on a server

Until this is done, proposal, report and client-page links only open on your own computer or network.

## You need
- A Linux server with Docker (1 GB of memory is enough to start) and a domain name pointing at it.
- Ports 80 and 443 open. Nothing else.

## Steps
1. Copy the project to the server.
2. `cp .env.example .env`, then `python3 scripts/generate_secrets.py` and fill in the values it lists.
   Set `AGENCYBD_DOMAIN=bd.yourcompany.com` and `AGENCYBD_PUBLIC_BASE_URL=https://bd.yourcompany.com`.
3. `docker compose -f docker-compose.yml -f docker-compose.https.yml up -d --build`
4. Set the sign-in passwords: `docker compose exec api python scripts/set_passwords.py`
5. Open your domain, sign in, then in Settings create a named account for each person with the second step turned on.

## Moving your existing data
Stop the app on your computer, copy `data/agency_bd.db` to `data/` on the server, then start it. Keep the same secrets in `.env`
(especially `AGENCYBD_HMAC_VAULT_KEY`), or saved mail passwords and the block list stop working.

## Backups
A copy is made daily in `data/backups`. Also copy that folder somewhere off the server.

## Not tested yet
These files have not been built or run on a real server.
