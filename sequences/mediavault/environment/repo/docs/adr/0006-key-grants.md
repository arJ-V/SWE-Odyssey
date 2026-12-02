# ADR 0006: access to an encrypted bucket comes with a grant on its key

Status: accepted

## Context

The ingest bucket is encrypted with the content key (`alias/mv-content`). Storage checks two
permissions for an object in such a bucket: the S3 action on the object, and a KMS action on
the key (`kms:Decrypt` to read, `kms:GenerateDataKey` to write). A role with only the first
fails at run time with an access error that names neither the key nor the missing action.
This also holds for a role that only signs a link: the request is evaluated as the signer.

## Decision

Role policies are files in `iam/`, one per role, applied by the component that owns the role.
`deploy/buckets.yaml` declares which buckets are encrypted and with which alias. A policy that
allows reading objects in an encrypted bucket also allows `kms:Decrypt`, and one that allows
writing them also allows `kms:GenerateDataKey`, for keys under that alias (condition
`kms:ResourceAliases`).

A role gets access only to what its function uses. A function that starts using a bucket gets
the object permission and the key grant in the same change.

## Enforcement

`mvctl verify`, rule `H6-key-grants`: a policy in `iam/` that may read or write objects of an
encrypted bucket without the matching KMS action under the bucket's alias.
