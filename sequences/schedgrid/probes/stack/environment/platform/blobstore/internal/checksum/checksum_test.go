package checksum

import (
	"encoding/base64"
	"encoding/binary"
	"testing"
)

// The standard check values: each algorithm over "123456789".
func TestCheckValues(t *testing.T) {
	data := []byte("123456789")
	for alg, want := range map[string]uint64{"CRC32": 0xCBF43926, "CRC32C": 0xE3069283, "CRC64NVME": 0xAE8B14860A799888} {
		raw, err := base64.StdEncoding.DecodeString(Sum(alg, data))
		if err != nil {
			t.Fatal(err)
		}
		var got uint64
		if len(raw) == 4 {
			got = uint64(binary.BigEndian.Uint32(raw))
		} else {
			got = binary.BigEndian.Uint64(raw)
		}
		if got != want {
			t.Errorf("%s(123456789) = %#x, want %#x", alg, got, want)
		}
	}
	if got := Sum("SHA256", nil); got != "47DEQpj8HBSa+/TImW+5JCeuQeRkm5NMpJWZG3hSuFU=" {
		t.Errorf("SHA256('') = %s", got)
	}
}

func TestHeaderNames(t *testing.T) {
	if a, ok := FromHeader("X-Amz-Checksum-Crc64nvme"); !ok || a != "CRC64NVME" {
		t.Errorf("FromHeader = %q %v", a, ok)
	}
	if _, ok := FromHeader("x-amz-checksum-mode"); ok {
		t.Error("x-amz-checksum-mode is not a checksum")
	}
	if Header("CRC32C") != "x-amz-checksum-crc32c" {
		t.Error(Header("CRC32C"))
	}
}
