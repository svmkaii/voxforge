fn main() {
    use std::hash::{Hash, Hasher};
    let service = "resources/voxforge-service.exe";
    println!("cargo:rerun-if-changed={service}");
    let mut hash = std::collections::hash_map::DefaultHasher::new();
    if let Ok(bytes) = std::fs::read(service) {
        bytes.hash(&mut hash);
    }
    println!("cargo:rustc-env=VOXFORGE_SERVICE_DIGEST={:016x}", hash.finish());
    tauri_build::build()
}
