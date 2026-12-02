-- Trigger to prevent inserting pending images for ignorable messages
CREATE TRIGGER IF NOT EXISTS trg_block_ignorable_pending
BEFORE INSERT ON pending_room_images
FOR EACH ROW
BEGIN
    SELECT CASE
        WHEN (
            SELECT is_ignorable FROM raw_messages WHERE id = NEW.room_id
        ) = 1 THEN
            RAISE(ABORT, 'Cannot insert pending image for ignorable message');
    END;
END;

-- Add column to raw_messages to cache ignorable flag
ALTER TABLE raw_messages ADD COLUMN IF NOT EXISTS is_ignorable INTEGER DEFAULT 0;
