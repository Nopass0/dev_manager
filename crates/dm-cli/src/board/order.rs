use super::{Board, Status};

pub(super) enum MoveError {
    MissingCard,
    StaleTarget,
}

impl Board {
    /// Insert a task immediately before an existing task in the target column,
    /// or append it when no anchor is supplied. Reject stale anchors before
    /// changing the board.
    pub(super) fn move_before(
        &mut self,
        id: &str,
        status: Status,
        before: Option<&str>,
    ) -> Result<(), MoveError> {
        let source = self
            .tasks
            .iter()
            .position(|task| task.id == id)
            .ok_or(MoveError::MissingCard)?;
        let destination = match before {
            Some(anchor) => {
                let index = self
                    .tasks
                    .iter()
                    .position(|task| task.id == anchor && task.status == status)
                    .ok_or(MoveError::StaleTarget)?;
                if index == source {
                    return Ok(());
                }
                index
            }
            None => self
                .tasks
                .iter()
                .rposition(|task| task.status == status)
                .map_or(self.tasks.len(), |index| index + 1),
        };
        let mut task = self.tasks.remove(source);
        task.status = status;
        self.tasks
            .insert(destination - usize::from(destination > source), task);
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn column(board: &Board, status: Status) -> Vec<&str> {
        board
            .tasks
            .iter()
            .filter(|task| task.status == status)
            .map(|task| task.title.as_str())
            .collect()
    }

    #[test]
    fn preserves_exact_column_order_and_rejects_stale_anchor() {
        let mut board = Board::default();
        let first = board.add("first", Status::Todo).unwrap().id.clone();
        let second = board.add("second", Status::Todo).unwrap().id.clone();
        let third = board.add("third", Status::Doing).unwrap().id.clone();
        assert!(
            board
                .move_before(&second, Status::Todo, Some(&first))
                .is_ok()
        );
        assert_eq!(column(&board, Status::Todo), ["second", "first"]);
        assert!(
            board
                .move_before(&first, Status::Doing, Some(&third))
                .is_ok()
        );
        assert_eq!(column(&board, Status::Doing), ["first", "third"]);
        assert!(matches!(
            board.move_before(&second, Status::Done, Some(&third)),
            Err(MoveError::StaleTarget)
        ));
        assert_eq!(column(&board, Status::Todo), ["second"]);
        assert!(board.move_before(&second, Status::Done, None).is_ok());
        assert_eq!(column(&board, Status::Done), ["second"]);
    }
}
