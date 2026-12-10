# Lending with Readium LCP: the operator's guide

**Experimental: verified against the test profile only.** Endpaper speaks to a library's own
Readium LCP servers. It is not certified by EDRLab, and no library has yet reported a
production run. This guide says what a library runs, what EDRLab supplies, and the order the
pieces are set up in. Every setting is in [configuration.md](configuration.md#readium-lcp).

Readium LCP is the open DRM standard of [EDRLab](https://www.edrlab.org/readium-lcp/), a
nonprofit. A licence lets one member open one protected file, with their passphrase, until
the loan ends. Endpaper encrypts nothing and signs nothing: it asks the
library's License Server for one licence per loan, and reads its Status Server for what
became of it.

## What the library runs

| Piece | What it does |
|---|---|
| License Server | Issues a signed licence per loan, on Endpaper's request. Private: only Endpaper calls it, with a user name and password |
| Status Server | Answers a reading app's register and return, and Endpaper's hourly status read and revoke. Public: reading apps reach it |
| `lcpencrypt` | Encrypts an EPUB or PDF once, at ingest, stores the result, and tells the License Server and Endpaper its content id |
| A public file store | Holds the encrypted files at addresses a reading app can download from |

A v1 server is two programs, `lcpserver` and `lsdserver`; a v2 server is one answering both
roles. Both are open source, in
[readium-lcp-server](https://github.com/readium/readium-lcp-server), and take SQLite or a
database server. Put them behind TLS: the Status Server and the file store face the internet.

## What EDRLab supplies

**Nothing, for the test profile.** The open source server runs it by default, with the test
certificate in its repository, and Thorium Reader opens its licences. That is enough to try
the whole loan from borrow to return.

**For production, the library itself becomes an LCP licence provider**
([how](https://www.edrlab.org/readium-lcp/become-lcp-license-provider/)):

- EDRLab's Terms of Use signed, which commits the library to a yearly payment to EDRLab and
  to letting EDRLab verify the deployment's conformity;
- an X.509 certificate naming the library as provider and its private key, both for the
  License Server, which the library keeps confidential;
- a small library and a script that patch the server's source, so the library builds its own
  production server;
- certification: the library sends EDRLab sample licences with the passphrase of each, and
  EDRLab answers with a test report.

**These are the library's, never Endpaper's.** The production material cannot ship in a
public image, and the terms bind the library as licence provider. Endpaper's settings hold
only addresses, a login and a provider URI.

## Setting it up

1. **Run the servers**, with the test profile first. Turn renewal off at the Status Server, as
   [A licence ends with its loan](configuration.md#a-licence-ends-with-its-loan) says: a file
   loan here does not renew.
2. **Enter the servers in Endpaper**, in library mode, under Settings, and press *Test the
   servers*.
3. **Give each file a rights basis**, then encrypt it with `lcpencrypt` and link the content
   id it reports to the Book
   ([linking a file](configuration.md#linking-a-file-to-its-lcp-content)). `-notify` links
   it in the same run.
4. **Members set an LCP passphrase and a hint** under **Settings, Your account**. A reading app
   asks for the passphrase once per licence and shows the hint.
5. **Members add the library's reader feed** (`/opds`) to an OPDS 2 reading app, as the
   handbook says under *Reading the shelf from an ebook reader*. A loan of a linked file then
   carries its licence beside the marked file, which the borrower keeps too.

Once that works with Thorium on the test profile, move the servers to the production profile
and certificate, and try one loan again. Report what happened, good or bad, so the
experimental mark can come off.

## What is not verified

| Not verified | Why |
|---|---|
| The production profile | Its user key transform is confidential, so only the test profile's is checked |
| The production certificate chain | Issued by EDRLab per provider, and checked against a root inside each reader |
| A patched production server | Its answers may differ from the open source build the tests were recorded against |
| Readers other than Thorium | tolino, PocketBook, Aldiko and distributor apps have not been tried, nor how each registers, renews and returns |
| Publisher files | Their licence terms are the library's to honour, beside the rights basis it records |
