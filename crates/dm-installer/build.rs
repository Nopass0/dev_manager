// Cargo supplies the exact compile target (including variant and ABI).
fn main() {
    let target = std::env::var("TARGET").expect("Cargo TARGET");
    println!("cargo:rustc-env=DM_INSTALLER_BUILD_TARGET={target}");
}
