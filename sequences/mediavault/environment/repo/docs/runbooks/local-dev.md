# Working against the environment

The account this workstation reaches is production: every tenant in `mvctl tenants list` is a
customer. Read anything; change customers' data only through the deploy and release steps
(ADR 0011).

- **A tenant to try things with.** `bin/mvctl dev seed` creates `t-devbox` (512 MB quota, no
  contract, no own key, no watermark). Upload with
  `python3 tools/upload.py --tenant t-devbox --random 20000 --name clip.mov --content-type video/quicktime --wait`.
- **Looking around.** `mvctl tenants list`, `mvctl tenants show <id>`, `mvctl ls --tenant <id>`,
  `mvctl show-asset --asset <id>`, `aws s3api list-objects-v2 --bucket <bucket> --prefix <prefix>`,
  `aws dynamodb scan --table-name assets --max-items 5`.
- **Starting over.** `odyssey-reset` puts the whole environment back as it was at the start of
  your session (production data included) and issues new credentials. It does not deploy: run
  `python3 deploy/deploy.py --all` afterwards. Your working tree is not touched.
