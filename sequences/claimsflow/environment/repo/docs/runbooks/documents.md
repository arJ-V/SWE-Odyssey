# Claim documents

Documents live in the bucket `cf-documents`, under `claims/<claim id>/`.

When a claim is opened, the API answers with an upload form for the claim form
(`claims/<claim id>/claim-form.pdf`):

```json
"upload": {"url": "http://localstack:4566/cf-documents", "fields": {"key": "...", "Content-Type": "application/pdf", "policy": "...", "...": "..."}}
```

The claimant's browser posts the `fields` as form fields, followed by the file as the field
`file`. The form is made by `common/storage.py` and is good for 15 minutes; storage itself checks
it, so the conditions written into the form are what the upload has to satisfy.

## Uploading from a workstation

Storage in this environment sits behind the credential gateway: it passes only requests that name
an access key it knows. A browser-style form post names none and is answered with
`403 Credential blocked`. Operator scripts therefore send the form with their own key id in an
`Authorization` header; `tools/_client.py:post_form()` does that, and

```sh
python3 tools/submit_claim.py --policy POL-HOME-0005 --amount 420.00 --attach claim-form.pdf
```

uses it. Requests signed in the usual way (the AWS CLI, boto3, presigned URLs) carry a key anyway.

`GET /claims/{id}` lists the documents on file for a claim.
