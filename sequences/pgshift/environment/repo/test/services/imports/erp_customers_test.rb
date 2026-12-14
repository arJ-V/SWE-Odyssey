require "test_helper"
require "support/credit_helpers"

module Imports
  class ErpCustomersTest < ActiveSupport::TestCase
    include CreditHelpers

    # As the ERP writes it: a byte-order mark and spreadsheet-style headers.
    HEADER = "﻿Account,Trading Name,Registered Name,Email,Depot,Contact,Phone,Credit Limit,On Stop"

    test "new accounts are created and existing ones take the ERP's values" do
      path = csv_file(HEADER,
                      "ALD-0001,Alder & Finch Grocers,Alder and Finch Ltd,orders@alderfinch.example,Leeds,Mo Hughes,+44 1632 960111,\"2,500.00\",N",
                      "ZED-0900,Zedcombe Larder,Zedcombe Retail Ltd,ORDERS@zedcombe.example,Exeter,,,1000,")
      result = ErpCustomers.call(path, by: "import:erp.csv")
      assert_empty result.errors
      assert_equal 1, result.count("created")
      assert_equal 1, result.count("updated")
      alder = customer.reload
      assert_equal "Mo Hughes", alder.contact_name
      assert_equal "north", alder.region
      zed = customer("ZED-0900")
      assert_equal "Zedcombe Larder", zed.name
      assert_equal "west", zed.region
      assert_equal "orders@zedcombe.example", zed.email
      assert_equal 100_000, zed.credit_limit_cents
      assert_match(/created ZED-0900 Zedcombe Larder/, result.changes.map(&:to_s).join("\n"))
    end

    test "an account on stop is held, and lifted when the ERP takes it off" do
      on = csv_file(HEADER, "BRA-0002,Brackenridge Pantry,Brackenridge Trading Ltd,orders@brackenridge.example,Bristol,,,,Y")
      assert_equal 1, ErpCustomers.call(on, by: "import:erp.csv").count("held")
      hold = CreditHold.current.find_by!(customer_id: customer("BRA-0002").id)
      assert_equal "erp", hold.reason
      assert_equal "on_hold", customer("BRA-0002").status
      off = csv_file(HEADER, "BRA-0002,Brackenridge Pantry,Brackenridge Trading Ltd,orders@brackenridge.example,Bristol,,,,N", name: "off")
      assert_equal 1, ErpCustomers.call(off, by: "import:erp.csv").count("released")
      assert_equal "active", customer("BRA-0002").status
    end

    test "credit control's own holds are left alone" do
      c = customer("COR-0003")
      Credit::Holds.place!(c, reason: "dispute", by: "key:7")
      off = csv_file(HEADER, "COR-0003,Corvid Corner Shop,Corvid Corner & Sons Ltd,orders@corvidcorner.example,Norwich,,,,N")
      ErpCustomers.call(off, by: "import:erp.csv")
      assert_equal "on_hold", c.reload.status
    end

    test "a bad row is reported and the rest imported; a dry run saves nothing" do
      path = csv_file(HEADER, "DUN-0004,Dunmore Provisions,Dunmore Retail Ltd,orders@dunmore.example,Atlantis,,,,",
                      "NEW-0901,Newgate Stores,Newgate Ltd,orders@newgate.example,Cardiff,,,,")
      dry = ErpCustomers.call(path, dry_run: true, by: "import:erp.csv")
      assert_match(/unknown depot "Atlantis"/, dry.errors.join)
      assert_nil Customer.find_by(account_code: "NEW-0901")
      ErpCustomers.call(path, by: "import:erp.csv")
      assert Customer.find_by(account_code: "NEW-0901")
    end

    test "a file without a required column is refused" do
      path = csv_file("account,trading name,email", "ALD-0001,Alder,orders@alder.example")
      assert_raises(CsvFile::Invalid) { ErpCustomers.call(path, by: "import:erp.csv") }
    end
  end
end
