package daily

import (
	"streamyard/internal/kiosk"
	"streamyard/pkg/money"
)

// cancelledTotal is the total a kiosk cancellation message takes off its day.
func cancelledTotal(value []byte) (int64, error) {
	m, err := kiosk.Parse(value)
	if err != nil {
		return 0, err
	}
	return money.ParseDecimal(m.Total, m.Currency)
}
