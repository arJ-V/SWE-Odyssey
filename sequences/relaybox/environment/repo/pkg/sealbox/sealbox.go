// Package sealbox seals secret values at rest (ADR 0008): AES-256-GCM under the deployment's
// sealing key, with additional data that names where the value lives, "<table>/<tenant id>/<row
// id>". A sealed value opens only with the same additional data, so it cannot be copied to
// another row or table in SQL: it must be opened and sealed again in Go.
//
// The columns that hold sealed values are listed in db/sealed.yaml; `relayctl verify` (C3-sealed)
// checks that every write to one of them passes a value produced by Seal.
package sealbox

import (
	"crypto/aes"
	"crypto/cipher"
	"crypto/rand"
	"encoding/hex"
	"errors"
	"fmt"
	"os"
	"strings"
)

const version byte = 1

// KeyEnv names the environment variable that holds the sealing key (64 hex digits).
const KeyEnv = "RELAY_SEAL_KEY"

// AD is the additional data of a value stored in table, for tenant, in the row named row.
func AD(table, tenant, row string) []byte {
	return []byte(table + "/" + tenant + "/" + row)
}

// Key reads the sealing key from the environment.
func Key() ([]byte, error) {
	raw := strings.TrimSpace(os.Getenv(KeyEnv))
	key, err := hex.DecodeString(raw)
	if err != nil || len(key) != 32 {
		return nil, fmt.Errorf("%s must be 64 hex digits (a 256-bit key)", KeyEnv)
	}
	return key, nil
}

// Seal encrypts plaintext for table/tenant/row.
func Seal(key []byte, table, tenant, row string, plaintext []byte) ([]byte, error) {
	aead, err := newAEAD(key)
	if err != nil {
		return nil, err
	}
	nonce := make([]byte, aead.NonceSize())
	if _, err := rand.Read(nonce); err != nil {
		return nil, err
	}
	out := append([]byte{version}, nonce...)
	return aead.Seal(out, nonce, plaintext, AD(table, tenant, row)), nil
}

// Open decrypts a value sealed for table/tenant/row.
func Open(key []byte, table, tenant, row string, sealed []byte) ([]byte, error) {
	aead, err := newAEAD(key)
	if err != nil {
		return nil, err
	}
	if len(sealed) < 1+aead.NonceSize()+aead.Overhead() || sealed[0] != version {
		return nil, errors.New("sealbox: not a sealed value")
	}
	nonce := sealed[1 : 1+aead.NonceSize()]
	plain, err := aead.Open(nil, nonce, sealed[1+aead.NonceSize():], AD(table, tenant, row))
	if err != nil {
		return nil, fmt.Errorf("sealbox: cannot open the value of %s/%s/%s (wrong key, or sealed for another place)", table, tenant, row)
	}
	return plain, nil
}

func newAEAD(key []byte) (cipher.AEAD, error) {
	if len(key) != 32 {
		return nil, errors.New("sealbox: the key must be 32 bytes")
	}
	block, err := aes.NewCipher(key)
	if err != nil {
		return nil, err
	}
	return cipher.NewGCM(block)
}
