//! P4: an OwnedSemaphorePermit returns to the Semaphore it came from, even after that semaphore
//! has been replaced by a new one (a snapshot rebuild).
use std::sync::Arc;
use tokio::sync::Semaphore;

#[tokio::main]
async fn main() {
    let old = Arc::new(Semaphore::new(2));
    let permit = old.clone().acquire_owned().await.unwrap();
    println!("old: {} available while one is held", old.available_permits());
    // Rebuild: a new semaphore takes the old one's place.
    let new = Arc::new(Semaphore::new(2));
    drop(permit);
    println!("after the release: old {} available, new {} available", old.available_permits(), new.available_permits());
    // A semaphore built from the old one's available count while a permit is out, then the permit
    // released: the new one never gets it back.
    let held = old.clone().acquire_owned().await.unwrap();
    let rebuilt = Arc::new(Semaphore::new(old.available_permits()));
    drop(held);
    println!("rebuilt from the available count (1) while one was held, after the release: rebuilt {} available", rebuilt.available_permits());
    let holds = old.available_permits() == 2 && new.available_permits() == 2 && rebuilt.available_permits() == 1;
    println!("P4 {}", if holds { "holds" } else { "does not hold" });
    std::process::exit(if holds { 0 } else { 1 });
}
