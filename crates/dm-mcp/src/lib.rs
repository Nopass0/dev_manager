//! Read-only MCP for an explicitly selected, trusted local project.
//!
//! The client can only query a bounded startup snapshot. The server does not
//! listen on a socket, execute commands, or open a client-specified path.

mod markers;
mod project;
mod protocol;

pub use project::ProjectSnapshot;
pub use protocol::{serve, serve_with_source_read};
