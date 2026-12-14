package s3api

import (
	"encoding/xml"
	"fmt"
	"net/http"
)

// APIError is an S3 error answer.
type APIError struct {
	Code    string
	Status  int
	Message string
	Bucket  string
	Key     string
}

func (e *APIError) Error() string { return e.Code + ": " + e.Message }

var errorDefs = map[string]struct {
	status int
	msg    string
}{
	"AccessDenied":                 {403, "Access Denied."},
	"AuthorizationHeaderMalformed": {400, "The authorization header is malformed."},
	"BadDigest":                    {400, "The Content-MD5 or checksum you specified did not match what was received."},
	"BucketAlreadyExists":          {409, "The requested bucket name is not available."},
	"BucketAlreadyOwnedByYou":      {409, "Your previous request to create the named bucket succeeded and you already own it."},
	"BucketNotEmpty":               {409, "The bucket you tried to delete is not empty."},
	"EntityTooSmall":               {400, "Your proposed upload is smaller than the minimum allowed object size."},
	"IncompleteBody":               {400, "You did not provide the number of bytes specified by the Content-Length HTTP header."},
	"InternalError":                {500, "We encountered an internal error. Please try again."},
	"InvalidAccessKeyId":           {403, "The AWS Access Key Id you provided does not exist in our records."},
	"InvalidArgument":              {400, "Invalid Argument."},
	"InvalidBucketName":            {400, "The specified bucket is not valid."},
	"InvalidDigest":                {400, "The Content-MD5 you specified is not valid."},
	"InvalidPart":                  {400, "One or more of the specified parts could not be found. The part may not have been uploaded, or the specified entity tag may not match the part's entity tag."},
	"InvalidPartOrder":             {400, "The list of parts was not in ascending order. Parts must be ordered by part number."},
	"InvalidRange":                 {416, "The requested range is not satisfiable."},
	"InvalidRequest":               {400, "Invalid Request."},
	"KeyTooLongError":              {400, "Your key is too long."},
	"MalformedXML":                 {400, "The XML you provided was not well-formed or did not validate against our published schema."},
	"MethodNotAllowed":             {405, "The specified method is not allowed against this resource."},
	"MissingContentLength":         {411, "You must provide the Content-Length HTTP header."},
	"NoSuchBucket":                 {404, "The specified bucket does not exist."},
	"NoSuchKey":                    {404, "The specified key does not exist."},
	"NoSuchUpload":                 {404, "The specified multipart upload does not exist. The upload ID may be invalid, or the upload may have been aborted or completed."},
	"NotImplemented":               {501, "A header or query you provided implies functionality that is not implemented."},
	"PreconditionFailed":           {412, "At least one of the pre-conditions you specified did not hold."},
	"ServiceUnavailable":           {503, "The store is starting or resetting."},
	"SignatureDoesNotMatch":        {403, "The request signature we calculated does not match the signature you provided. Check your key and signing method."},
	"StorageFull":                  {507, "The store's write budget would be exceeded by this request."},
	"XAmzContentSHA256Mismatch":    {400, "The provided 'x-amz-content-sha256' header does not match what was computed."},
}

// apiErr makes an error; an optional format and arguments replace the standard message.
func apiErr(code string, msg ...any) *APIError {
	def, ok := errorDefs[code]
	if !ok {
		def = errorDefs["InternalError"]
	}
	e := &APIError{Code: code, Status: def.status, Message: def.msg}
	if len(msg) > 0 {
		e.Message = fmt.Sprintf(msg[0].(string), msg[1:]...)
	}
	return e
}

func (e *APIError) on(bucket, key string) *APIError {
	e.Bucket, e.Key = bucket, key
	return e
}

type errorBody struct {
	XMLName    xml.Name `xml:"Error"`
	Code       string   `xml:"Code"`
	Message    string   `xml:"Message"`
	BucketName string   `xml:"BucketName,omitempty"`
	Key        string   `xml:"Key,omitempty"`
	Resource   string   `xml:"Resource"`
	RequestID  string   `xml:"RequestId"`
	HostID     string   `xml:"HostId"`
}

// HostID is fixed, so error bodies are a function of the request sequence.
const HostID = "odyssey-blobstore"

func (q *request) fail(e *APIError) {
	h := q.w.Header()
	h.Set("Content-Type", "application/xml")
	if q.r.Method == http.MethodHead {
		h.Set("Content-Length", "0")
		q.w.WriteHeader(e.Status)
		return
	}
	body := errorBody{Code: e.Code, Message: e.Message, BucketName: e.Bucket, Key: e.Key,
		Resource: q.r.URL.Path, RequestID: q.requestID, HostID: HostID}
	out, _ := xml.Marshal(body)
	out = append([]byte(xml.Header), out...)
	h.Set("Content-Length", fmt.Sprint(len(out)))
	q.w.WriteHeader(e.Status)
	q.w.Write(out)
}

func (q *request) writeXML(status int, v any) {
	out, err := xml.Marshal(v)
	if err != nil {
		q.fail(apiErr("InternalError"))
		return
	}
	out = append([]byte(xml.Header), out...)
	h := q.w.Header()
	h.Set("Content-Type", "application/xml")
	h.Set("Content-Length", fmt.Sprint(len(out)))
	q.w.WriteHeader(status)
	q.w.Write(out)
}
