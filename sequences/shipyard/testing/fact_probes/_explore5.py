import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from _probe import *
name = f"probe-x5-{suffix()}"
lam = make_function(name, value="one")
s3 = client("s3")
try: s3.create_bucket(Bucket="probe-art")
except Exception: pass
def settle_ms():
    return round(settle(name)*1000)
print("--- warm $LATEST then update code")
for i in range(3):
    invoke(name)
    lam.update_function_code(FunctionName=name, ZipFile=zip_bytes({"handler.py": HANDLER % f"w{i}"}))
    print("warm latest: code settle ms", settle_ms())
    invoke(name)
    lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VALUE": f"w{i}"}})
    print("warm latest: cfg settle ms", settle_ms())
print("--- big zips via S3")
for mb in (1, 5, 20):
    blob = os.urandom(mb * 1024 * 1024)
    t = time.monotonic(); z = zip_bytes({"handler.py": HANDLER % f"big{mb}", "pad.bin": blob}); tz = time.monotonic() - t
    t = time.monotonic(); s3.put_object(Bucket="probe-art", Key=f"b{mb}.zip", Body=z); tu = time.monotonic() - t
    t = time.monotonic(); r = lam.update_function_code(FunctionName=name, S3Bucket="probe-art", S3Key=f"b{mb}.zip"); tc = time.monotonic() - t
    print(f"{mb} MB: zip {tz:.2f}s upload {tu:.2f}s update call {tc:.2f}s status {r.get('LastUpdateStatus')} settle ms", settle_ms())
    try:
        lam.update_function_code(FunctionName=name, S3Bucket="probe-art", S3Key=f"b{mb}.zip"); time.sleep(0.2)
        lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VALUE": f"b{mb}"}}); print("  cfg after 0.2s ok")
    except ClientError as e: print("  cfg after 0.2s:", e.response["Error"]["Code"])
    settle(name)
    v = lam.publish_version(FunctionName=name)
    t = time.monotonic(); out = invoke(name, v["Version"]); print("  cold invoke", round(time.monotonic()-t, 2), out[0]["marker"])
print("--- zip direct 5MB")
z = zip_bytes({"handler.py": HANDLER % "direct", "pad.bin": os.urandom(5*1024*1024)})
t = time.monotonic(); lam.update_function_code(FunctionName=name, ZipFile=z); print("direct call", round(time.monotonic()-t,2), "settle ms", settle_ms())
lam.delete_function(FunctionName=name)
