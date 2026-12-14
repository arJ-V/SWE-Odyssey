class ErrorsTest < Minitest::Test
  def error(status, code = nil, fields: nil)
    body = code ? { "error" => { "code" => code, "message" => "m", "fields" => fields }.compact } : { "raw" => "x" }
    CratelineClient::Error.for(status, body)
  end

  def test_classes_by_code
    assert_instance_of CratelineClient::BadRequest, error(400, "bad_request")
    assert_instance_of CratelineClient::Unauthorized, error(401, "unauthorized")
    assert_instance_of CratelineClient::Forbidden, error(403, "forbidden")
    assert_instance_of CratelineClient::NotFound, error(404, "not_found")
    assert_instance_of CratelineClient::Conflict, error(409, "conflict")
    assert_instance_of CratelineClient::ValidationFailed, error(422, "validation_failed")
    assert_instance_of CratelineClient::FeatureDisabled, error(422, "feature_disabled")
  end

  def test_classes_by_status_without_a_code
    assert_instance_of CratelineClient::NotFound, error(404)
    assert_instance_of CratelineClient::ServerError, error(500)
    assert_instance_of CratelineClient::Error, error(418)
  end

  def test_every_class_is_an_error
    [CratelineClient::BadRequest, CratelineClient::ValidationFailed, CratelineClient::ServerError].each do |klass|
      assert klass <= CratelineClient::Error
    end
    refute CratelineClient::ConnectionFailed <= CratelineClient::Error
  end

  def test_fields
    e = error(422, "validation_failed", fields: { "quantity" => ["must be greater than 0"] })
    assert_equal({ "quantity" => ["must be greater than 0"] }, e.fields)
    assert_equal({}, error(404, "not_found").fields)
  end

  def test_validation_through_a_resource
    client = client_with(FakeTransport.error(422, "validation_failed", "Quantity must be greater than 0",
                                             fields: { "quantity" => ["must be greater than 0"] }))
    e = assert_raises(CratelineClient::ValidationFailed) { client.orders.add_line(4, product_id: 12, quantity: 0) }
    assert_equal ["must be greater than 0"], e.fields["quantity"]
  end
end
